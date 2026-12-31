//! The download queue: games and BIOS files from RomM onto this computer.
//!
//! A few jobs run at once and the rest wait their turn.  A file is written
//! beside its final place as a `.part` and moved there when it is whole, so a
//! broken transfer never looks installed, and the next try asks only for the
//! bytes that are missing.  Unfinished jobs are kept on disk for the next run.

use std::collections::{HashMap, VecDeque};
use std::fs::{self, File};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::mpsc::{sync_channel, Receiver, RecvTimeoutError};
use std::sync::{Arc, Mutex, MutexGuard, PoisonError};
use std::thread;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use reqwest::blocking::Response;
use serde_json::{json, Value};

use crate::domain::naming::{bios_target, install_path, is_multi_file, rom_file, InstallError};
use crate::domain::program::run;
use crate::domain::romm::{RomMClient, RomMError};
use crate::domain::saves::parse_iso;
use crate::domain::state::{Files, StateStore};

/// A job in one of these states owns its destination.
const ACTIVE: [&str; 4] = ["queued", "downloading", "verifying", "extracting"];
/// What an emulator can open of a disc dump, most specific first.
pub(super) const DISC_ENTRIES: [&str; 9] = [
    ".m3u", ".cue", ".ccd", ".mds", ".gdi", ".toc", ".chd", ".iso", ".cso",
];
/// Whole games in one file that their emulators cannot open from inside an
/// archive.  Some of these endings mean other things elsewhere (`.3ds` is also
/// a 3D model), so one counts only as the biggest file there.
const GAME_IMAGES: [&str; 22] = [
    // GameCube and Wii
    ".rvz", ".wbfs", ".gcm", ".gcz", ".wia", ".ciso", // Wii U
    ".wua", ".wux", ".wud", ".wuhb", // Switch
    ".xci", ".xcz", ".nsp", ".nsz", // 3DS
    ".3ds", ".cci", ".cxi", ".cia", ".3dsx", // Dreamcast, PlayStation, Vita
    ".cdi", ".pbp", ".vpk",
];
/// What starts a Wii U game that is a folder: its program, or the contents
/// list of a download from Nintendo.
pub(super) const TITLE_ENTRIES: [&str; 2] = [".rpx", ".tmd"];
const ARCHIVES: [&str; 3] = [".zip", ".7z", ".rar"];
/// A folder with one of these in it is a disc itself and keeps its shape.
pub(super) const DISC_ROOTS: [&str; 1] = ["PS3_GAME"];
const PARTIALS: [&str; 6] = [
    ".part",
    ".download.zip",
    ".download.zip.part",
    ".download.7z",
    ".download.7z.part",
    ".extracting",
];
/// What a job keeps on disk: enough to ask RomM for the rest again.
const SAVED: [&str; 14] = [
    "id",
    "server",
    "kind",
    "name",
    "platform",
    "dest",
    "total",
    "status",
    "rom_id",
    "firmware_id",
    "bios_set",
    "platform_id",
    "bios_root",
    "sent",
];
/// Left free on the disk after an install.
const HEADROOM: u64 = 64 * 1024 * 1024;

fn now() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0.0, |duration| duration.as_secs_f64())
}

fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

fn text(value: &Value) -> String {
    value.as_str().unwrap_or("").to_string()
}

fn gigabytes(bytes: u64) -> f64 {
    bytes as f64 / 1e9
}

pub(super) fn suffix(name: &str) -> String {
    Path::new(name)
        .extension()
        .map(|ext| format!(".{}", ext.to_string_lossy().to_lowercase()))
        .unwrap_or_default()
}

pub(super) fn is_archive(name: &str) -> bool {
    ARCHIVES.contains(&suffix(name).as_str())
}

pub(crate) fn looks_like_html(head: &[u8]) -> bool {
    let text = String::from_utf8_lossy(head).to_lowercase();
    let text = text.trim_start();
    text.starts_with("<!doctype")
        || text.starts_with("<html")
        || text.contains("<title>just a moment")
}

/// Free space where a path will be, even before its folder exists.
pub(crate) fn free_bytes(path: &str) -> Option<u64> {
    let there = Path::new(path).ancestors().skip(1).find(|at| at.exists())?;
    fs4::available_space(there).ok()
}

pub(super) fn remove(path: &Path) {
    if path.is_dir() && !path.is_symlink() {
        let _ = fs::remove_dir_all(path);
    } else {
        let _ = fs::remove_file(path);
    }
}

/// Rename, or copy when the two are on different disks.
fn move_to(source: &Path, target: &Path) -> std::io::Result<()> {
    if fs::rename(source, target).is_ok() {
        return Ok(());
    }
    if source.is_dir() {
        fs::create_dir_all(target)?;
        for entry in fs::read_dir(source)? {
            let entry = entry?;
            move_to(&entry.path(), &target.join(entry.file_name()))?;
        }
        return fs::remove_dir_all(source);
    }
    fs::copy(source, target)?;
    fs::remove_file(source)
}

// -- archives -------------------------------------------------------------------

/// Where a member goes below the target, refused when that would be outside.
pub(crate) fn safe_member(name: &str) -> Result<PathBuf, String> {
    let name = name.replace('\\', "/");
    let refuse = || Err("The archive contains a path outside the install folder.".to_string());
    if name.starts_with('/') {
        return refuse();
    }
    let mut out = PathBuf::new();
    for part in name.split('/').filter(|part| !matches!(*part, "" | ".")) {
        if part == ".." || (cfg!(windows) && part.contains(':')) {
            return refuse();
        }
        out.push(part);
    }
    Ok(out)
}

/// Whether an archive is a zip, going by its first bytes: libraries hold 7z
/// and rar files named .zip, and the other way round.
pub(super) fn is_zip(archive: &Path) -> bool {
    let mut head = [0u8; 4];
    let read = File::open(archive).and_then(|mut file| file.read_exact(&mut head));
    match read {
        Ok(()) if &head[..2] == b"PK" => true,
        Ok(()) if head == *b"7z\xbc\xaf" || &head == b"Rar!" => false,
        _ => suffix(&archive.to_string_lossy()) == ".zip",
    }
}

fn open_zip(archive: &Path) -> Result<zip::ZipArchive<File>, String> {
    let name = archive.file_name().unwrap_or_default().to_string_lossy();
    File::open(archive)
        .ok()
        .and_then(|file| zip::ZipArchive::new(file).ok())
        .ok_or_else(|| format!("{name} is not a readable zip archive."))
}

/// The app's own 7z reader, for a system without a tool that opens one: a new
/// Ubuntu, and every phone.  Nothing where the archive is not a 7z.
fn open_seven_zip(archive: &Path) -> Option<sevenz_rust2::ArchiveReader<File>> {
    let mut head = [0u8; 6];
    File::open(archive).ok()?.read_exact(&mut head).ok()?;
    if head != *b"7z\xbc\xaf\x27\x1c" {
        return None;
    }
    sevenz_rust2::ArchiveReader::open(archive, sevenz_rust2::Password::empty()).ok()
}

fn seven_zip_members(archive: &Path) -> Option<Vec<(String, u64)>> {
    let reader = open_seven_zip(archive)?;
    let files = reader.archive().files.iter();
    Some(
        files
            .filter(|file| !file.is_directory() && !file.is_anti_item())
            .map(|file| (file.name().to_string(), file.size()))
            .collect(),
    )
}

fn extract_seven_zip(
    mut reader: sevenz_rust2::ArchiveReader<File>,
    target: &Path,
    cancel: &AtomicBool,
) -> Result<(), Stop> {
    let mut stopped = None;
    let done = reader.for_each_entries(|file, data| {
        if file.is_anti_item() {
            return Ok(true);
        }
        let mut write = || {
            if cancel.load(Ordering::SeqCst) {
                return Err(Stop::Canceled);
            }
            let failed = |error: std::io::Error| Stop::Failed(error.to_string());
            let path = target.join(safe_member(file.name())?);
            if file.is_directory() {
                return fs::create_dir_all(&path).map_err(failed);
            }
            fs::create_dir_all(path.parent().unwrap_or(target)).map_err(failed)?;
            let mut out = File::create(&path).map_err(failed)?;
            std::io::copy(data, &mut out).map(|_| ()).map_err(failed)
        };
        write().map(|()| true).map_err(|stop| {
            stopped = Some(stop);
            std::io::Error::other("stopped").into()
        })
    });
    match (stopped, done) {
        (Some(stop), _) => Err(stop),
        (None, Err(error)) => Err(Stop::Failed(error.to_string())),
        (None, Ok(())) => Ok(()),
    }
}

/// The 7-Zip tools or bsdtar, whichever is here; Windows ships the latter as
/// `tar`, and it reads 7z and rar.
fn run_tool(seven: &[&str], tar: &[&str], archive: &Path) -> Result<(bool, String), String> {
    for tool in ["7z", "7za", "7zr", "bsdtar", "tar"] {
        let is_seven = tool.starts_with('7');
        let mut argv = vec![tool];
        argv.extend(if is_seven { seven } else { tar });
        let ran = run(&argv, Duration::from_secs(30 * 60));
        if ran.ok() {
            return Ok((is_seven, ran.out));
        }
        if ran.code.is_some() {
            let name = archive.file_name().unwrap_or_default().to_string_lossy();
            // The tar of a Linux reads neither format, whatever the archive.
            if tool == "tar" && cfg!(target_os = "linux") {
                return Err(format!(
                    "This system has nothing that opens {name}. Install 7-Zip and try again."
                ));
            }
            let said = format!("{}\n{}", ran.out, ran.err);
            return Err(format!(
                "{tool} could not read {name}: {}",
                said.trim().lines().last().unwrap_or("no output"),
            ));
        }
    }
    Err("No 7z or tar is installed, so this archive cannot be read.".to_string())
}

/// The files of an archive with their unpacked sizes; zero where unknown.
pub(super) fn members(archive: &Path) -> Result<Vec<(String, u64)>, String> {
    if is_zip(archive) {
        let mut bundle = open_zip(archive)?;
        let mut out = Vec::new();
        for index in 0..bundle.len() {
            let member = bundle
                .by_index_raw(index)
                .map_err(|error| error.to_string())?;
            if !member.is_dir() {
                let name = member.name().map_err(|error| error.to_string())?;
                out.push((name.into_owned(), member.size()));
            }
        }
        return Ok(out);
    }
    let path = archive.to_string_lossy();
    let listed = run_tool(&["l", "-slt", "-ba", &path], &["-tf", &path], archive);
    let (seven, listing) = match listed {
        Ok(listed) => listed,
        Err(error) => return seven_zip_members(archive).ok_or(error),
    };
    let listing = listing.replace("\r\n", "\n");
    if !seven {
        let names = listing.lines().map(str::trim);
        return Ok(names
            .filter(|name| !name.is_empty() && !name.ends_with('/'))
            .map(|name| (name.to_string(), 0))
            .collect());
    }
    let mut out = Vec::new();
    for entry in listing.split("\n\n") {
        let value = |key: &str| {
            let mut lines = entry.lines().filter_map(|line| line.split_once(" = "));
            lines
                .find(|(name, _)| name.trim() == key)
                .map(|(_, value)| value.trim())
        };
        if let Some(name) = value("Path").filter(|_| value("Folder") != Some("+")) {
            let size = value("Size")
                .and_then(|size| size.parse().ok())
                .unwrap_or(0);
            out.push((name.to_string(), size));
        }
    }
    Ok(out)
}

/// The one file that is the whole game: the biggest there, when it is an image.
/// A listing without sizes has no biggest file, so there any image will do.
pub(super) fn game_image(files: &[(String, u64)]) -> Option<&str> {
    let biggest = files.iter().map(|(_, size)| *size).max()?;
    files
        .iter()
        .filter(|(_, size)| *size == biggest)
        .find(|(name, _)| GAME_IMAGES.contains(&suffix(name).as_str()))
        .map(|(name, _)| name.as_str())
}

/// Whether the archive is a disc an emulator cannot open from inside it.  A
/// set of loose ROM files is the game itself and stays an archive.
pub(super) fn holds_a_disc(members: &[(String, u64)]) -> bool {
    let has = |ends: &[&str]| {
        members
            .iter()
            .any(|(name, _)| ends.contains(&suffix(name).as_str()))
    };
    // A PS3 game is a folder: nothing in it has an ending of its own.
    let is_folder = members.iter().any(|(name, _)| {
        let mut parts = name.split(['/', '\\']);
        parts.any(|part| DISC_ROOTS.contains(&part))
    });
    is_folder || has(&DISC_ENTRIES) || has(&TITLE_ENTRIES) || game_image(members).is_some()
}

pub(super) fn extract(archive: &Path, target: &Path, cancel: &AtomicBool) -> Result<(), Stop> {
    let failed = |error: std::io::Error| Stop::Failed(error.to_string());
    fs::create_dir_all(target).map_err(failed)?;
    if !is_zip(archive) {
        let (path, out) = (archive.to_string_lossy(), target.to_string_lossy());
        let into = format!("-o{out}");
        let unpacked = run_tool(
            &["x", "-y", &into, &path],
            &["-xf", &path, "-C", &out],
            archive,
        );
        return match (unpacked, open_seven_zip(archive)) {
            (Ok(_), _) => Ok(()),
            (Err(_), Some(reader)) => extract_seven_zip(reader, target, cancel),
            (Err(error), None) => Err(error.into()),
        };
    }
    let mut bundle = open_zip(archive)?;
    for index in 0..bundle.len() {
        if cancel.load(Ordering::SeqCst) {
            return Err(Stop::Canceled);
        }
        let mut member = bundle
            .by_index(index)
            .map_err(|error| Stop::Failed(error.to_string()))?;
        if member.is_dir() {
            continue;
        }
        let name = member
            .name()
            .map_err(|error| Stop::Failed(error.to_string()))?;
        let path = target.join(safe_member(&name)?);
        fs::create_dir_all(path.parent().unwrap_or(target)).map_err(failed)?;
        let mut out = File::create(&path).map_err(failed)?;
        std::io::copy(&mut member, &mut out).map_err(failed)?;
    }
    Ok(())
}

/// Archives wrap a game in a folder of its name, and the target is already
/// that folder: take the one level out.
pub(super) fn unwrap_folder(folder: &Path) {
    let Ok(entries) = fs::read_dir(folder) else {
        return;
    };
    let shown: Vec<_> = entries
        .flatten()
        .filter(|entry| !entry.file_name().to_string_lossy().starts_with('.'))
        .collect();
    let is_root = |name: &str| DISC_ROOTS.contains(&name);
    if shown
        .iter()
        .any(|entry| is_root(&entry.file_name().to_string_lossy()))
    {
        return;
    }
    let mut folders = shown.iter().filter(|entry| entry.path().is_dir());
    let (Some(inner), None) = (folders.next(), folders.next()) else {
        return;
    };
    let inner = inner.path();
    for entry in fs::read_dir(&inner).into_iter().flatten().flatten() {
        let target = folder.join(entry.file_name());
        if !target.exists() {
            let _ = fs::rename(entry.path(), target);
        }
    }
    let _ = fs::remove_dir(&inner);
}

/// Move an unpacked tree into the game's folder.
pub(super) fn settle(staging: &Path, dest: &Path) -> std::io::Result<()> {
    unwrap_folder(staging);
    fs::create_dir_all(dest)?;
    for entry in fs::read_dir(staging)? {
        let entry = entry?;
        let target = dest.join(entry.file_name());
        if target.is_dir() {
            remove(&target);
        }
        move_to(&entry.path(), &target)?;
    }
    let _ = fs::remove_dir_all(staging);
    Ok(())
}

// -- one transfer ---------------------------------------------------------------

/// Why a job ended before its file was in place.
pub(super) enum Stop {
    Canceled,
    Failed(String),
}

impl From<String> for Stop {
    fn from(message: String) -> Self {
        Stop::Failed(message)
    }
}

impl From<std::io::Error> for Stop {
    fn from(error: std::io::Error) -> Self {
        Stop::Failed(error.to_string())
    }
}

/// What a response says before its first byte.
struct Head {
    kind: String,
    length: u64,
    /// The whole file's size, when only the rest of it was sent.
    whole: Option<u64>,
    /// When the server last changed the file, if it says.
    modified: Option<SystemTime>,
}

enum Piece {
    Head(Head),
    Bytes(Vec<u8>),
    End,
    Failed(RomMError),
}

fn lost(message: String) -> RomMError {
    RomMError::new(message, 0, Value::Null, "offline")
}

/// "Wed, 23 Dec 2026 15:53:30 GMT", in any case.
fn http_date(date: &str) -> Option<SystemTime> {
    const MONTHS: [&str; 12] = [
        "jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec",
    ];
    let date = date.to_lowercase();
    let words: Vec<&str> = date.split_whitespace().collect();
    let [_, day, month, year, time, "gmt"] = words[..] else {
        return None;
    };
    let month = MONTHS.iter().position(|name| *name == month)? + 1;
    let seconds = parse_iso(&format!("{year}-{month:02}-{day:0>2}T{time}Z"))?;
    (seconds >= 0.0).then(|| UNIX_EPOCH + Duration::from_secs_f64(seconds))
}

/// A response read on a thread of its own, so a job waiting for a slow server
/// still notices that it was canceled.
struct Transfer<'a> {
    pieces: Receiver<Piece>,
    cancel: &'a AtomicBool,
}

impl<'a> Transfer<'a> {
    fn start(
        cancel: &'a AtomicBool,
        open: impl FnOnce() -> Result<Response, RomMError> + Send + 'static,
    ) -> Self {
        let (send, pieces) = sync_channel(4);
        thread::spawn(move || {
            let mut response = match open() {
                Ok(response) => response,
                Err(error) => {
                    let _ = send.send(Piece::Failed(error));
                    return;
                }
            };
            let header = |name: &str| {
                let value = response.headers().get(name)?.to_str().ok()?;
                Some(value.trim().to_lowercase())
            };
            let range = header("content-range");
            let whole = range.and_then(|range| range.rsplit_once('/')?.1.parse().ok());
            let length = header("content-length").and_then(|length| length.parse().ok());
            let length = length.unwrap_or(0);
            let head = Head {
                kind: header("content-type").unwrap_or_default(),
                length,
                whole: (response.status().as_u16() == 206).then(|| whole.unwrap_or(0)),
                modified: header("last-modified").and_then(|date| http_date(&date)),
            };
            if send.send(Piece::Head(head)).is_err() {
                return;
            }
            let mut buffer = vec![0; 1024 * 1024];
            loop {
                let piece = match response.read(&mut buffer) {
                    Ok(0) => Piece::End,
                    Ok(read) => Piece::Bytes(buffer[..read].to_vec()),
                    Err(error) => Piece::Failed(lost(error.to_string())),
                };
                let last = !matches!(piece, Piece::Bytes(_));
                if send.send(piece).is_err() || last {
                    return;
                }
            }
        });
        Transfer { pieces, cancel }
    }

    fn next(&self) -> Result<Piece, Stop> {
        loop {
            if self.cancel.load(Ordering::SeqCst) {
                return Err(Stop::Canceled);
            }
            match self.pieces.recv_timeout(Duration::from_millis(100)) {
                Ok(piece) => return Ok(piece),
                Err(RecvTimeoutError::Timeout) => {}
                Err(RecvTimeoutError::Disconnected) => {
                    return Err(Stop::Failed("The download stopped unexpectedly.".into()))
                }
            }
        }
    }

    /// The answer itself: a refusal here may have another way around it.
    fn head(&self) -> Result<Result<Head, RomMError>, Stop> {
        Ok(match self.next()? {
            Piece::Head(head) => Ok(head),
            Piece::Failed(error) => Err(error),
            Piece::Bytes(_) | Piece::End => Err(lost("RomM did not answer.".into())),
        })
    }
}

// -- the queue ------------------------------------------------------------------

enum Work {
    Rom {
        rom: Value,
        platform: String,
        /// The list it goes on: the server's it was asked of.
        files: Files,
    },
    Firmware(Value),
    /// Firmware that is many files, fetched and shown as one.
    FirmwareSet(Vec<Value>),
}

struct Job {
    row: Value,
    cancel: Arc<AtomicBool>,
    /// Taken by the worker that runs it.
    work: Option<(Work, RomMClient)>,
}

impl Job {
    fn status(&self) -> &str {
        self.row["status"].as_str().unwrap_or("")
    }

    fn active(&self) -> bool {
        ACTIVE.contains(&self.status())
    }

    fn public(&self) -> Value {
        let number = |key: &str| self.row[key].as_f64().unwrap_or(0.0);
        let progress = if number("total") > 0.0 {
            (number("received") / number("total")).min(1.0)
        } else if self.status() == "done" {
            1.0
        } else {
            0.0
        };
        let mut row = self.row.clone();
        row["progress"] = json!(progress);
        row
    }
}

#[derive(Default)]
struct Queue {
    /// In the order they were asked for.
    jobs: Vec<Job>,
    waiting: VecDeque<String>,
    running: usize,
    /// Jobs of an earlier run that were not asked for again yet.
    left: Vec<Value>,
}

impl Queue {
    fn job(&mut self, id: &str) -> Option<&mut Job> {
        self.jobs.iter_mut().find(|job| job.row["id"] == id)
    }
}

struct Inner {
    state: Arc<StateStore>,
    log_file: Option<PathBuf>,
    queue_file: Option<PathBuf>,
    limit: usize,
    queue: Mutex<Queue>,
    /// One writer per file: a canceled job cleans up before the next one
    /// writes its first byte.
    places: Mutex<HashMap<String, Arc<Mutex<()>>>>,
    /// One writer of the queue file.
    saving: Mutex<()>,
    bios_done: AtomicU64,
}

#[derive(Clone)]
pub struct DownloadManager(Arc<Inner>);

impl DownloadManager {
    /// `queue_file` is where unfinished jobs wait for the next run, and
    /// `limit` how many jobs may run at once.
    pub fn new(
        state: Arc<StateStore>,
        log_file: Option<PathBuf>,
        queue_file: Option<PathBuf>,
        limit: usize,
    ) -> Self {
        let left = queue_file
            .as_ref()
            .and_then(|path| fs::read_to_string(path).ok())
            .and_then(|text| serde_json::from_str::<Vec<Value>>(&text).ok())
            .unwrap_or_default();
        let queue = Queue {
            left: left
                .into_iter()
                .filter(|row| row["kind"].is_string())
                .collect(),
            ..Queue::default()
        };
        DownloadManager(Arc::new(Inner {
            state,
            log_file,
            queue_file,
            limit: limit.max(1),
            queue: Mutex::new(queue),
            places: Mutex::default(),
            saving: Mutex::default(),
            bios_done: AtomicU64::new(0),
        }))
    }

    pub fn log(&self, message: &str) {
        let Some(path) = &self.0.log_file else {
            return;
        };
        if let Some(parent) = path.parent() {
            let _ = fs::create_dir_all(parent);
        }
        if let Ok(mut file) = fs::OpenOptions::new().create(true).append(true).open(path) {
            let at = crate::domain::state::now_stamp();
            let _ = writeln!(file, "{at} {message}");
        }
    }

    /// How many BIOS files arrived in this run: what was scanned before one
    /// did is old.
    pub fn bios_done(&self) -> u64 {
        self.0.bios_done.load(Ordering::SeqCst)
    }

    fn save(&self) {
        let Some(path) = &self.0.queue_file else {
            return;
        };
        let _saving = lock(&self.0.saving);
        let queue = lock(&self.0.queue);
        let mut rows = queue.left.clone();
        rows.extend(queue.jobs.iter().filter(|job| job.active()).map(|job| {
            let keys = SAVED.iter().filter(|key| !job.row[**key].is_null());
            Value::Object(
                keys.map(|key| (key.to_string(), job.row[*key].clone()))
                    .collect(),
            )
        }));
        drop(queue);
        let temp = path.with_extension("json.tmp");
        let written = fs::create_dir_all(path.parent().unwrap_or(Path::new(".")))
            .and_then(|()| fs::write(&temp, json!(rows).to_string()))
            .and_then(|()| fs::rename(&temp, path));
        if let Err(error) = written {
            self.log(&format!("could not save the transfer queue: {error}"));
        }
    }

    fn update(&self, id: &str, fields: Value) {
        let mut moved = false;
        if let Some(job) = lock(&self.0.queue).job(id) {
            // Canceled is final, though the worker may still be winding down.
            let canceled = job.status() == "canceled";
            for (key, value) in fields.as_object().into_iter().flatten() {
                if key == "status" {
                    if canceled {
                        continue;
                    }
                    moved = true;
                }
                job.row[key] = value.clone();
            }
        }
        // Progress arrives several times a second; only a new state is saved.
        if moved {
            self.save();
        }
    }

    /// One job as the page reads it; null when it is not in the list.
    pub fn row(&self, id: &str) -> Value {
        let mut queue = lock(&self.0.queue);
        queue.job(id).map_or(Value::Null, |job| job.public())
    }

    /// The newest jobs first.
    pub fn list(&self) -> Vec<Value> {
        let here = self.0.state.server();
        let queue = lock(&self.0.queue);
        let row = |job: &Job| {
            let mut row = job.public();
            // Another server's number is another game here.
            if row["rom_id"].is_number() && row["server"] != here.as_str() {
                row["rom_id"] = json!(0);
            }
            row
        };
        queue.jobs.iter().rev().take(50).map(row).collect()
    }

    pub fn active(&self) -> bool {
        lock(&self.0.queue).jobs.iter().any(Job::active)
    }

    /// Whether this game is still coming in.
    pub fn installing(&self, rom_id: i64) -> bool {
        let here = self.0.state.server();
        let queue = lock(&self.0.queue);
        let mut jobs = queue.jobs.iter().filter(|job| job.active());
        jobs.any(|job| job.row["rom_id"] == rom_id && job.row["server"] == here.as_str())
    }

    /// Drop finished and canceled rows; a failed one stays to be read.
    pub fn clear_finished(&self) -> usize {
        let mut queue = lock(&self.0.queue);
        let before = queue.jobs.len();
        queue
            .jobs
            .retain(|job| !matches!(job.status(), "done" | "canceled"));
        before - queue.jobs.len()
    }

    /// Stop a job now: it reads as canceled before this returns, and its
    /// worker cleans up behind it.
    pub fn cancel(&self, id: &str) -> Option<Value> {
        let row = {
            let mut queue = lock(&self.0.queue);
            let job = queue.job(id)?;
            if job.active() {
                job.cancel.store(true, Ordering::SeqCst);
                job.row["status"] = json!("canceled");
                job.row["finished_at"] = json!(now());
                job.row["speed"] = json!(0.0);
            }
            job.public()
        };
        self.save();
        Some(row)
    }

    /// The jobs an earlier run left unfinished.
    pub fn left(&self) -> Vec<Value> {
        lock(&self.0.queue).left.clone()
    }

    /// One of those was asked for again, or can no longer be.
    pub fn settle_left(&self, id: &str) {
        lock(&self.0.queue).left.retain(|row| row["id"] != id);
        self.save();
    }

    /// Say that a job goes on from an earlier run.
    pub fn mark_resumed(&self, id: &str) {
        self.update(id, json!({"resumed": true}));
    }

    /// Say which of RomM's requests a job answers, so canceling the request
    /// there ends this job and no other.
    pub fn mark_sent(&self, id: &str, request: &str) {
        self.update(id, json!({"sent": request}));
        self.save();
    }

    fn add(&self, queue: &mut Queue, mut row: Value, work: Work, client: RomMClient) -> Value {
        let id = format!("j-{}", &uuid::Uuid::new_v4().simple().to_string()[..10]);
        for (key, value) in [
            ("id", json!(id)),
            ("server", json!(self.0.state.server())),
            ("received", json!(0)),
            ("status", json!("queued")),
            ("error", json!("")),
            ("started_at", json!(now())),
            ("finished_at", Value::Null),
            ("speed", json!(0.0)),
        ] {
            row[key] = value;
        }
        let job = Job {
            row,
            cancel: Arc::default(),
            work: Some((work, client)),
        };
        let row = job.public();
        queue.jobs.push(job);
        queue.waiting.push_back(id);
        if queue.running < self.0.limit {
            queue.running += 1;
            let this = self.clone();
            thread::spawn(move || this.work());
        }
        row
    }

    /// Install a game.  Asked again while it runs, it answers with that job;
    /// an installed one answers as done.
    pub fn add_rom(
        &self,
        rom: &Value,
        mapping: &Value,
        client: RomMClient,
    ) -> Result<Value, InstallError> {
        let dest = install_path(rom, mapping)?;
        let rom_id = rom["id"].as_i64().unwrap_or(0);
        let name = text(&rom["name"]);
        let shown = |name: &str, other: &str| match name {
            "" => other.to_string(),
            name => name.to_string(),
        };
        let this_game = shown(&name, "This game");
        let size = ["fs_size_bytes", "size"]
            .iter()
            .find_map(|key| rom[key].as_u64().filter(|size| *size > 0))
            .unwrap_or(0);
        // Checked and added under one lock: two clicks must not make two
        // writers of one file.
        let files = self.0.state.here();
        let here = self.0.state.server();
        let mut queue = lock(&self.0.queue);
        let mut running = queue.jobs.iter().filter(|job| job.active());
        let same = |job: &&Job| job.row["rom_id"] == rom_id && job.row["server"] == here.as_str();
        if let Some(job) = running.clone().find(same) {
            let mut row = job.public();
            row["shared"] = json!(true);
            return Ok(row);
        }
        // Two RomM entries can share a file name.
        if let Some(job) = running.find(|job| job.row["kind"] == "rom" && job.row["dest"] == dest) {
            return Err(InstallError::with_payload(
                format!(
                    "{this_game} would be written to the same file as {}, which is installing \
                     now. Finish or cancel that install first.",
                    shown(&text(&job.row["name"]), "another game")
                ),
                json!({"dest_conflict": true, "dest": dest, "active_job_id": job.row["id"],
                       "active_rom_id": job.row["rom_id"]}),
            ));
        }
        let installs = self.0.state.installs();
        let owner = installs.iter().find(|entry| {
            let id = entry["rom_id"].as_i64().unwrap_or(0);
            id > 0 && id != rom_id && Path::new(&text(&entry["path"])) == Path::new(&dest)
        });
        if let Some(owner) = owner {
            return Err(InstallError::with_payload(
                format!(
                    "{this_game} would overwrite {}, which is already installed under the same \
                     file name. Rename one of them in RomM, or remove that install first.",
                    shown(&text(&owner["name"]), "another game")
                ),
                json!({"dest_conflict": true, "dest": dest, "existing_rom_id": owner["rom_id"],
                       "existing_name": text(&owner["name"])}),
            ));
        }
        let platform = text(&mapping["platform"]);
        let mut entry = self.0.state.install_for(rom_id);
        let places = [PathBuf::from(&dest), unpacked(&dest, "")];
        let other = self.0.state.elsewhere(&places).filter(|_| entry.is_none());
        if let Some(other) = other {
            // The same file from two servers is one game, already here.
            if size == 0 || other["size"].as_u64() != Some(size) {
                return Err(InstallError::with_payload(
                    format!(
                        "{this_game} would overwrite {}, which was installed from another RomM \
                         server under the same file name. Uninstall it there first.",
                        shown(&text(&other["name"]), "another game")
                    ),
                    json!({"dest_conflict": true, "dest": dest,
                           "existing_name": text(&other["name"])}),
                ));
            }
            entry = Some(self.0.state.adopt(rom, &other, &platform));
        }
        if let Some(entry) = entry {
            let size = entry["size"]
                .as_u64()
                .filter(|size| *size > 0)
                .unwrap_or(size);
            return Ok(json!({
                "id": format!("already-{rom_id}"),
                "kind": "rom",
                "rom_id": rom_id,
                "name": name,
                "platform": text(&mapping["platform"]),
                "dest": entry["path"],
                "total": size,
                "received": size,
                "status": "done",
                "error": "",
                "already": true,
                "progress": 1.0,
                "started_at": now(),
                "finished_at": now(),
            }));
        }
        if size > 0 && free_bytes(&dest).is_some_and(|free| free < size + HEADROOM) {
            return Err(InstallError::new(format!(
                "Not enough free space for {this_game} ({:.1} GB needed).",
                gigabytes(size)
            )));
        }
        let row = json!({"kind": "rom", "name": name, "platform": platform, "dest": dest,
                         "total": size, "rom_id": rom_id});
        let work = Work::Rom {
            rom: rom.clone(),
            platform,
            files,
        };
        let row = self.add(&mut queue, row, work, client);
        drop(queue);
        self.save();
        Ok(row)
    }

    /// Fetch BIOS files, except those already here in full.
    pub fn add_bios(
        &self,
        platform: &Value,
        firmware: &[Value],
        root: &str,
        client: &RomMClient,
    ) -> Result<Vec<Value>, InstallError> {
        if root.is_empty() {
            return Err(InstallError::new(
                "No BIOS folder is set on this machine. Choose where games should be stored first.",
            ));
        }
        let slug = match text(&platform["fs_slug"]) {
            slug if slug.is_empty() => text(&platform["slug"]),
            slug => slug,
        };
        let mut out = Vec::new();
        for item in firmware {
            let dest = bios_target(item, root);
            let size = item["file_size_bytes"].as_u64().unwrap_or(0);
            if fs::metadata(&dest).is_ok_and(|meta| meta.len() == size) {
                continue;
            }
            let mut queue = lock(&self.0.queue);
            let mut running = queue.jobs.iter().filter(|job| job.active());
            if let Some(job) = running.find(|job| job.row["dest"] == dest) {
                out.push(job.public());
                continue;
            }
            let name = match text(&item["file_name"]) {
                name if name.is_empty() => "firmware".to_string(),
                name => name,
            };
            let row = json!({"kind": "bios", "name": name, "platform": slug, "dest": dest,
                             "total": size, "firmware_id": item["id"],
                             "platform_id": platform["id"], "bios_root": root});
            let work = Work::Firmware(item.clone());
            out.push(self.add(&mut queue, row, work, client.clone()));
        }
        self.save();
        Ok(out)
    }

    /// Fetch firmware that is many files as one job: what is not here yet.
    /// `None` when all of it is.
    pub fn add_bios_set(
        &self,
        platform: &Value,
        name: &str,
        firmware: &[Value],
        root: &str,
        client: &RomMClient,
    ) -> Result<Option<Value>, InstallError> {
        if root.is_empty() {
            return Err(InstallError::new(
                "No BIOS folder is set on this machine. Choose where games should be stored first.",
            ));
        }
        let size = |item: &Value| item["file_size_bytes"].as_u64().unwrap_or(0);
        let mut left = firmware.to_vec();
        left.retain(|item| {
            !fs::metadata(bios_target(item, root)).is_ok_and(|meta| meta.len() == size(item))
        });
        let Some(first) = left.first().map(|item| bios_target(item, root)) else {
            return Ok(None);
        };
        // The folder the files share, with the set's name: one job each.
        let folder = Path::new(&first).parent().unwrap_or(Path::new(root));
        let dest = folder.join(name).to_string_lossy().into_owned();
        let slug = match text(&platform["fs_slug"]) {
            slug if slug.is_empty() => text(&platform["slug"]),
            slug => slug,
        };
        let row = json!({"kind": "bios", "name": name, "platform": slug, "dest": dest,
                         "total": left.iter().map(size).sum::<u64>(), "bios_set": name,
                         "platform_id": platform["id"], "bios_root": root});
        let mut queue = lock(&self.0.queue);
        let mut running = queue.jobs.iter().filter(|job| job.active());
        if let Some(job) = running.find(|job| job.row["dest"] == dest) {
            return Ok(Some(job.public()));
        }
        let job = self.add(&mut queue, row, Work::FirmwareSet(left), client.clone());
        drop(queue);
        self.save();
        Ok(Some(job))
    }

    // -- the workers --------------------------------------------------------

    /// Run waiting jobs until none is left.
    fn work(&self) {
        loop {
            let next = {
                let mut queue = lock(&self.0.queue);
                let Some(id) = queue.waiting.pop_front() else {
                    queue.running -= 1;
                    return;
                };
                // A canceled job may be cleared before its turn comes.
                queue.job(&id).and_then(|job| {
                    let (work, client) = job.work.take()?;
                    Some((id, work, client, job.cancel.clone(), text(&job.row["dest"])))
                })
            };
            let Some((id, work, client, cancel, dest)) = next else {
                continue;
            };
            if let Err(Stop::Failed(message)) = self.run(&id, work, &client, &cancel, &dest) {
                self.log(&format!("job {id} failed: {message}"));
                self.update(
                    &id,
                    json!({"status": "error", "error": message, "finished_at": now()}),
                );
            }
            self.update(&id, json!({"speed": 0.0}));
        }
    }

    fn run(
        &self,
        id: &str,
        work: Work,
        client: &RomMClient,
        cancel: &AtomicBool,
        dest: &str,
    ) -> Result<(), Stop> {
        let place = lock(&self.0.places)
            .entry(dest.to_string())
            .or_default()
            .clone();
        let _place = lock(&place);
        if cancel.load(Ordering::SeqCst) {
            return Err(Stop::Canceled);
        }
        self.update(id, json!({"status": "downloading"}));
        if let Some(folder) = Path::new(dest).parent() {
            fs::create_dir_all(folder)?;
        }
        let fetching = Fetching {
            manager: self,
            id,
            cancel,
            before: 0,
        };
        let ended = match &work {
            Work::Rom {
                rom,
                platform,
                files,
            } => fetching.rom(rom, platform, files, dest, client),
            Work::Firmware(item) => fetching.firmware(item, dest, client),
            Work::FirmwareSet(items) => fetching.firmware_set(items, client, &self.row(id)),
        };
        if matches!(ended, Err(Stop::Canceled)) {
            for partial in PARTIALS {
                remove(Path::new(&format!("{dest}{partial}")));
            }
            remove(&unpacked(dest, ".extracting"));
        }
        ended?;
        let row = self.row(id);
        let total = row["total"].as_u64().filter(|total| *total > 0);
        let received = total.or(row["received"].as_u64());
        self.update(
            id,
            json!({"status": "done", "finished_at": now(), "received": received}),
        );
        Ok(())
    }
}

/// The folder an archive is unpacked to: its name without the ending.
fn unpacked(dest: &str, ending: &str) -> PathBuf {
    let name = if is_archive(dest) {
        Path::new(dest)
            .with_extension("")
            .to_string_lossy()
            .into_owned()
    } else {
        dest.to_string()
    };
    PathBuf::from(name + ending)
}

/// One running job.
struct Fetching<'a> {
    manager: &'a DownloadManager,
    id: &'a str,
    cancel: &'a AtomicBool,
    /// What the job's earlier files came to.
    before: u64,
}

impl Fetching<'_> {
    /// Each file in turn. The ones that arrived stay when a later one fails,
    /// so the next try asks only for the rest.
    fn firmware_set(&self, items: &[Value], client: &RomMClient, row: &Value) -> Result<(), Stop> {
        let root = text(&row["bios_root"]);
        let mut before = 0;
        for item in items {
            if self.cancel.load(Ordering::SeqCst) {
                return Err(Stop::Canceled);
            }
            let dest = bios_target(item, &root);
            let one = Fetching { before, ..*self };
            if let Err(stop) = one.firmware(item, &dest, client) {
                remove(&part_of(Path::new(&dest)));
                return Err(stop);
            }
            before += item["file_size_bytes"].as_u64().unwrap_or(0);
        }
        Ok(())
    }

    fn firmware(&self, item: &Value, dest: &str, client: &RomMClient) -> Result<(), Stop> {
        let (client, firmware) = (client.clone(), item["id"].as_i64().unwrap_or(0));
        let name = match text(&item["file_name"]) {
            name if name.is_empty() => "firmware.bin".to_string(),
            name => name,
        };
        let shown = name.clone();
        let transfer = Transfer::start(self.cancel, move || client.open_firmware(firmware, &name));
        let head = transfer.head()?.map_err(|error| error.message)?;
        self.write(&transfer, Path::new(dest), 0, head.length)?;
        self.manager.0.bios_done.fetch_add(1, Ordering::SeqCst);
        self.manager.log(&format!("bios {shown} -> {dest}"));
        Ok(())
    }

    fn rom(
        &self,
        rom: &Value,
        platform: &str,
        files: &Files,
        dest: &str,
        client: &RomMClient,
    ) -> Result<(), Stop> {
        let rom_id = rom["id"].as_i64().unwrap_or(0);
        let file = rom_file(rom).unwrap_or(Value::Null);
        let name = [&file["file_name"], &rom["fs_name"], &rom["file_name"]]
            .into_iter()
            .map(text)
            .find(|name| !name.is_empty())
            .ok_or_else(|| "The server did not name a file for this game.".to_string())?;
        // RomM packs a game of many files before it sends the first byte.
        let idle = Duration::from_secs(if is_multi_file(rom) { 900 } else { 90 });
        let open = |offset: u64| {
            let (client, name) = (client.clone(), name.clone());
            Transfer::start(self.cancel, move || {
                client.open_content(rom_id, &name, offset, idle)
            })
        };
        let mut transfer = open(0);
        let mut head = transfer.head()?.map_err(|error| error.message)?;
        let lower = name.to_lowercase();
        let archive = if head.kind.contains("zip") || lower.ends_with(".zip") {
            ".download.zip"
        } else if head.kind.contains("7z") || lower.ends_with(".7z") {
            ".download.7z"
        } else {
            ""
        };
        let file = PathBuf::from(format!("{dest}{archive}"));
        let part = part_of(&file);
        // A file the server has changed since then is not the one this began.
        let begun = fs::metadata(&part).ok();
        let written = begun.as_ref().and_then(|meta| meta.modified().ok());
        if written.zip(head.modified).is_some_and(|(at, new)| new > at) {
            remove(&part);
        }
        let mut offset = fs::metadata(&part).map_or(0, |meta| meta.len());
        if offset > 0 {
            transfer = open(offset);
            match transfer.head()? {
                Ok(rest) => head = rest,
                // Nothing to send after that byte: not the same file any more.
                Err(error) if error.status == 416 => {
                    remove(&part);
                    transfer = open(0);
                    head = transfer.head()?.map_err(|error| error.message)?;
                }
                Err(error) => return Err(Stop::Failed(error.message)),
            }
            if head.whole.is_none() {
                offset = 0;
            }
        }
        let expected = match head.whole {
            Some(0) => offset + head.length,
            Some(whole) => whole,
            None => head.length,
        };
        self.write(&transfer, &file, offset, expected)?;
        let mut installed = PathBuf::from(dest);
        if archive == ".download.zip" && is_multi_file(rom) {
            let unpacked = self.unpack(&file, &installed);
            remove(&file);
            unpacked?;
        } else if !archive.is_empty() {
            installed = self.keep_or_unpack(rom, &file, dest)?;
        }
        if self.cancel.load(Ordering::SeqCst) {
            return Err(Stop::Canceled);
        }
        let size = ["fs_size_bytes", "size"]
            .iter()
            .find_map(|key| rom[key].as_i64().filter(|size| *size > 0))
            .or(self.manager.row(self.id)["received"].as_i64())
            .unwrap_or(0);
        let installed = installed.to_string_lossy();
        self.manager
            .0
            .state
            .record_install_in(files, rom, &installed, size, platform);
        self.manager.log(&format!(
            "installed rom {rom_id} {} -> {installed}",
            rom["name"]
        ));
        Ok(())
    }

    /// An archive with a disc in it becomes a folder; any other stays the file
    /// that was sent.
    fn keep_or_unpack(&self, rom: &Value, archive: &Path, dest: &str) -> Result<PathBuf, Stop> {
        let name = Path::new(dest).file_name().unwrap_or_default();
        let name = name.to_string_lossy();
        let keep = || fs::rename(archive, dest);
        let members = match members(archive) {
            Ok(members) => members,
            Err(error) => {
                keep()?;
                let note = format!("{name}: {error}; kept the archive as delivered");
                self.manager.log(&note);
                return Ok(dest.into());
            }
        };
        if is_multi_file(rom) || !holds_a_disc(&members) {
            keep()?;
            return Ok(dest.into());
        }
        let target = unpacked(dest, "");
        let needed: u64 = members.iter().map(|(_, size)| size).sum();
        let free = free_bytes(dest).unwrap_or(u64::MAX);
        if needed > 0 && free < needed.saturating_add(HEADROOM) {
            keep()?;
            return Err(Stop::Failed(format!(
                "Not enough free space to unpack {name} ({:.1} GB needed, {:.1} GB free).",
                gigabytes(needed),
                gigabytes(free)
            )));
        }
        match self.unpack(archive, &target) {
            Ok(()) => {
                remove(archive);
                let count = members.len();
                let note = format!("unpacked {count} files of {name} -> {}", target.display());
                self.manager.log(&note);
                Ok(target)
            }
            Err(Stop::Failed(error)) => {
                keep()?;
                Err(Stop::Failed(format!(
                    "{name} could not be unpacked: {error}"
                )))
            }
            Err(stop) => Err(stop),
        }
    }

    fn unpack(&self, archive: &Path, target: &Path) -> Result<(), Stop> {
        self.manager
            .update(self.id, json!({"status": "extracting"}));
        let staging = PathBuf::from(format!("{}.extracting", target.display()));
        remove(&staging);
        let done = extract(archive, &staging, self.cancel).and_then(|()| {
            if self.cancel.load(Ordering::SeqCst) {
                return Err(Stop::Canceled);
            }
            Ok(settle(&staging, target)?)
        });
        if done.is_err() {
            remove(&staging);
        }
        done
    }

    /// Write a response beside its place and move it there when it is whole.
    /// `offset` is how much an earlier try left, `expected` the whole size,
    /// zero when RomM did not say.
    fn write(
        &self,
        transfer: &Transfer,
        dest: &Path,
        offset: u64,
        expected: u64,
    ) -> Result<(), Stop> {
        let part = part_of(dest);
        if self.manager.row(self.id)["total"].as_u64().unwrap_or(0) == 0 {
            self.manager.update(self.id, json!({"total": expected}));
        }
        let mut file = if offset > 0 {
            fs::OpenOptions::new().append(true).open(&part)?
        } else {
            File::create(&part)?
        };
        let mut received = offset;
        let started = Instant::now();
        let mut told = started;
        loop {
            match transfer.next()? {
                Piece::Head(_) => {}
                Piece::Bytes(bytes) => {
                    file.write_all(&bytes)?;
                    received += bytes.len() as u64;
                }
                Piece::End => break,
                // What arrived stays, for the next try to go on from.
                Piece::Failed(error) => return Err(Stop::Failed(error.message)),
            }
            if told.elapsed() > Duration::from_millis(150) {
                told = Instant::now();
                let speed = (received - offset) as f64 / started.elapsed().as_secs_f64();
                let progress = json!({"received": self.before + received, "speed": speed});
                self.manager.update(self.id, progress);
            }
        }
        file.sync_all()?;
        drop(file);
        if expected > 0 && received != expected {
            remove(&part);
            return Err(Stop::Failed(format!(
                "The download stopped early ({received} of {expected} bytes); nothing was installed."
            )));
        }
        let mut head = Vec::new();
        File::open(&part)?.take(512).read_to_end(&mut head)?;
        if looks_like_html(&head) {
            remove(&part);
            return Err(Stop::Failed(
                "The server returned a web page instead of the file. \
                 Check this ROM or BIOS on the server, then try again."
                    .into(),
            ));
        }
        fs::rename(&part, dest)?;
        self.manager
            .update(self.id, json!({"received": self.before + received}));
        Ok(())
    }
}

fn part_of(dest: &Path) -> PathBuf {
    PathBuf::from(format!("{}.part", dest.display()))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::domain::romm::RomMClient;
    use std::io::Write as IoWrite;
    use std::net::TcpListener;

    struct Stub {
        base: String,
    }

    fn read_request(stream: &mut std::net::TcpStream) -> (String, Vec<u8>) {
        let mut buffer = Vec::new();
        let mut chunk = [0u8; 4096];
        let header_end = loop {
            let read = stream.read(&mut chunk).unwrap_or(0);
            if read == 0 {
                break None;
            }
            buffer.extend_from_slice(&chunk[..read]);
            if let Some(pos) = buffer.windows(4).position(|window| window == b"\r\n\r\n") {
                break Some(pos + 4);
            }
        };
        let end = header_end.unwrap_or(buffer.len());
        let head = String::from_utf8_lossy(&buffer[..end]).to_string();
        let mut body = buffer[end..].to_vec();
        let length = head
            .lines()
            .find_map(|line| {
                let (name, value) = line.split_once(':')?;
                if name.eq_ignore_ascii_case("content-length") {
                    value.trim().parse::<usize>().ok()
                } else {
                    None
                }
            })
            .unwrap_or(0);
        while body.len() < length {
            let read = stream.read(&mut chunk).unwrap_or(0);
            if read == 0 {
                break;
            }
            body.extend_from_slice(&chunk[..read]);
        }
        (head, body)
    }

    fn stub_server(
        handler: impl Fn(&str) -> (u16, String, Vec<u8>, bool) + Send + 'static,
    ) -> Stub {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        thread::spawn(move || {
            for stream in listener.incoming() {
                let Ok(mut stream) = stream else {
                    continue;
                };
                let (head, _body) = read_request(&mut stream);
                let target = head
                    .lines()
                    .next()
                    .and_then(|line| line.split_whitespace().nth(1))
                    .unwrap_or("")
                    .to_string();
                let (status, content_type, body, slow) = handler(&target);
                let reason = match status {
                    200 => "OK",
                    404 => "Not Found",
                    500 => "Internal Server Error",
                    _ => "Status",
                };
                let response_head = format!(
                    "HTTP/1.1 {status} {reason}\r\nContent-Type: {content_type}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                    body.len()
                );
                let _ = stream.write_all(response_head.as_bytes());
                if slow {
                    for chunk in body.chunks(64 * 1024) {
                        if stream.write_all(chunk).is_err() {
                            break;
                        }
                        let _ = stream.flush();
                        thread::sleep(std::time::Duration::from_millis(20));
                    }
                } else {
                    let _ = stream.write_all(&body);
                }
                let _ = stream.flush();
            }
        });
        Stub {
            base: format!("http://127.0.0.1:{port}"),
        }
    }

    fn temp_dir(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "rommarcade-core-test-{name}-{}-{}",
            std::process::id(),
            uuid::Uuid::new_v4().simple()
        ));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn wait_for(mut check: impl FnMut() -> bool) {
        let deadline = std::time::Instant::now() + std::time::Duration::from_secs(10);
        while std::time::Instant::now() < deadline {
            if check() {
                return;
            }
            thread::sleep(std::time::Duration::from_millis(10));
        }
        panic!("condition not reached in time");
    }

    fn make_zip(members: &[(&str, &[u8])]) -> Vec<u8> {
        use zip::write::SimpleFileOptions;
        let mut cursor = std::io::Cursor::new(Vec::new());
        {
            let mut writer = zip::ZipWriter::new(&mut cursor);
            for (name, bytes) in members {
                writer
                    .start_file(*name, SimpleFileOptions::default())
                    .unwrap();
                writer.write_all(bytes).unwrap();
            }
            writer.finish().unwrap();
        }
        cursor.into_inner()
    }

    #[test]
    fn a_single_file_rom_downloads_records_the_install_and_reports_done() {
        let body = b"NES-HEADER-".to_vec();
        let expected = body.clone();
        let stub = stub_server(move |target| {
            assert_eq!(target, "/api/roms/7/content/Mario.nes");
            (
                200,
                "application/octet-stream".to_string(),
                body.clone(),
                false,
            )
        });
        let dir = temp_dir("single");
        let state = Arc::new(StateStore::new(Some(dir.join("state.json"))));
        let manager = DownloadManager::new(state.clone(), Some(dir.join("log.txt")), None, 2);
        let client =
            RomMClient::new(&stub.base, Some(json!({"mode": "none"})), true, None).unwrap();
        let rom = json!({
            "id": 7, "name": "Mario", "fs_name": "Mario.nes", "fs_size_bytes": expected.len(),
            "files": [{"file_name": "Mario.nes", "is_top_level": true, "category": "game"}]
        });
        let mapping = json!({"path": dir.join("roms/nes").to_string_lossy(), "platform": "nes"});
        let job = manager.add_rom(&rom, &mapping, client).unwrap();
        let id = job["id"].as_str().unwrap().to_string();
        wait_for(|| {
            manager
                .list()
                .iter()
                .find(|job| job["id"] == json!(id))
                .map(|job| job["status"] == json!("done"))
                .unwrap_or(false)
        });
        let job = manager
            .list()
            .into_iter()
            .find(|job| job["id"] == json!(id))
            .unwrap();
        assert_eq!(job["progress"], json!(1.0));
        assert_eq!(job["received"], json!(expected.len()));
        let installed = dir.join("roms/nes/Mario.nes");
        assert_eq!(fs::read(&installed).unwrap(), expected);
        assert!(state.install_for(7).is_some());
        assert!(!dir.join("roms/nes/Mario.nes.part").exists());
    }

    #[test]
    fn a_multi_file_zip_extracts_a_flattened_tree_and_records_the_folder() {
        let archive = make_zip(&[("Game/default.xbe", b"XBE"), ("Game/content/a.bin", b"AAA")]);
        let expected_archive = archive.clone();
        let stub = stub_server(move |_target| {
            (
                200,
                "application/zip".to_string(),
                expected_archive.clone(),
                false,
            )
        });
        let dir = temp_dir("zip");
        let state = Arc::new(StateStore::new(Some(dir.join("state.json"))));
        let manager = DownloadManager::new(state.clone(), None, None, 2);
        let client =
            RomMClient::new(&stub.base, Some(json!({"mode": "none"})), true, None).unwrap();
        let rom = json!({
            "id": 11, "name": "Xbox Rip", "fs_name": "Xbox Rip.zip", "fs_name_no_ext": "Xbox Rip",
            "has_multiple_files": false, "fs_size_bytes": archive.len(),
            "files": [
                {"file_name": "default.xbe", "is_top_level": true, "category": "game"},
                {"file_name": "a.bin", "is_top_level": true, "category": "game"}
            ]
        });
        let mapping = json!({
            "path": dir.join("roms").join("xbox").to_string_lossy(),
            "platform": "xbox"
        });
        let job = manager.add_rom(&rom, &mapping, client).unwrap();
        let id = job["id"].as_str().unwrap().to_string();
        wait_for(|| {
            manager
                .list()
                .iter()
                .find(|job| job["id"] == json!(id))
                .map(|job| job["status"] == json!("done"))
                .unwrap_or(false)
        });
        assert_eq!(
            fs::read(
                dir.join("roms")
                    .join("xbox")
                    .join("Xbox Rip")
                    .join("default.xbe")
            )
            .unwrap(),
            b"XBE"
        );
        assert_eq!(
            fs::read(
                dir.join("roms")
                    .join("xbox")
                    .join("Xbox Rip")
                    .join("content")
                    .join("a.bin")
            )
            .unwrap(),
            b"AAA"
        );
        let record = state.install_for(11).unwrap();
        assert_eq!(
            record["path"],
            json!(dir
                .join("roms")
                .join("xbox")
                .join("Xbox Rip")
                .to_string_lossy())
        );
    }

    #[test]
    fn an_html_challenge_is_refused_and_leaves_no_installed_file() {
        let body = b"<!DOCTYPE html><html><title>Just a moment</title></html>".to_vec();
        let stub = stub_server(move |_| {
            (
                200,
                "application/octet-stream".to_string(),
                body.clone(),
                false,
            )
        });
        let dir = temp_dir("html");
        let state = Arc::new(StateStore::new(Some(dir.join("state.json"))));
        let manager = DownloadManager::new(state.clone(), None, None, 2);
        let client =
            RomMClient::new(&stub.base, Some(json!({"mode": "none"})), true, None).unwrap();
        let rom = json!({
            "id": 13, "name": "Fake", "fs_name": "Fake.zip", "fs_size_bytes": 52,
            "files": [{"file_name": "Fake.zip", "is_top_level": true, "category": "game"}]
        });
        let mapping = json!({"path": dir.join("roms/nes").to_string_lossy(), "platform": "nes"});
        let job = manager.add_rom(&rom, &mapping, client).unwrap();
        let id = job["id"].as_str().unwrap().to_string();
        wait_for(|| {
            manager
                .list()
                .iter()
                .find(|job| job["id"] == json!(id))
                .map(|job| job["status"] == json!("error"))
                .unwrap_or(false)
        });
        let job = manager
            .list()
            .into_iter()
            .find(|job| job["id"] == json!(id))
            .unwrap();
        assert!(job["error"].as_str().unwrap().contains("web page"));
        assert!(!dir.join("roms/nes/Fake.zip").exists());
        assert!(!dir.join("roms/nes/Fake.zip.part").exists());
        assert!(state.install_for(13).is_none());
    }

    #[test]
    fn cancel_stops_a_slow_download_and_removes_the_partial_file() {
        let body = vec![b'x'; 2 * 1024 * 1024];
        let expected = body.clone();
        let stub = stub_server(move |_| {
            (
                200,
                "application/octet-stream".to_string(),
                expected.clone(),
                true,
            )
        });
        let dir = temp_dir("cancel");
        let state = Arc::new(StateStore::new(Some(dir.join("state.json"))));
        let manager = DownloadManager::new(state.clone(), None, None, 2);
        let client =
            RomMClient::new(&stub.base, Some(json!({"mode": "none"})), true, None).unwrap();
        let rom = json!({
            "id": 17, "name": "Slow", "fs_name": "Slow.nes", "fs_size_bytes": body.len(),
            "files": [{"file_name": "Slow.nes", "is_top_level": true, "category": "game"}]
        });
        let mapping = json!({"path": dir.join("roms/nes").to_string_lossy(), "platform": "nes"});
        let job = manager.add_rom(&rom, &mapping, client).unwrap();
        let id = job["id"].as_str().unwrap().to_string();
        wait_for(|| {
            manager
                .list()
                .iter()
                .find(|job| job["id"] == json!(id))
                .map(|job| job["status"] == json!("downloading"))
                .unwrap_or(false)
        });
        let canceled = manager.cancel(&id).unwrap();
        assert_eq!(canceled["status"], json!("canceled"));
        thread::sleep(std::time::Duration::from_millis(400));
        assert!(!dir.join("roms/nes/Slow.nes").exists());
        assert!(!dir.join("roms/nes/Slow.nes.part").exists());
        assert!(state.install_for(17).is_none());
    }

    fn manager_at(dir: &Path, limit: usize) -> DownloadManager {
        let state = Arc::new(StateStore::new(Some(dir.join("state.json"))));
        DownloadManager::new(state, None, Some(dir.join("transfers.json")), limit)
    }

    fn client_of(stub: &Stub) -> RomMClient {
        RomMClient::new(&stub.base, Some(json!({"mode": "none"})), true, None).unwrap()
    }

    fn rom_of(id: i64, file: &str, size: usize) -> Value {
        json!({"id": id, "name": format!("Game {id}"), "fs_name": file, "fs_size_bytes": size,
               "files": [{"file_name": file, "is_top_level": true, "category": "game"}]})
    }

    fn mapping_of(dir: &Path) -> Value {
        json!({"path": dir.join("roms").to_string_lossy(), "platform": "nes"})
    }

    fn status_of(manager: &DownloadManager, id: &Value) -> String {
        let row = manager.list().into_iter().find(|job| job["id"] == *id);
        row.map_or(String::new(), |row| text(&row["status"]))
    }

    #[test]
    fn two_games_never_write_one_file_and_a_second_click_joins_the_first() {
        let stub = stub_server(|_| (200, "x".into(), vec![b'x'; 1024 * 1024], true));
        let dir = temp_dir("conflict");
        let manager = manager_at(&dir, 1);
        let add = |id, file| {
            let rom = rom_of(id, file, 1024 * 1024);
            manager.add_rom(&rom, &mapping_of(&dir), client_of(&stub))
        };
        let first = add(1, "A.nes").unwrap();
        assert_eq!(add(1, "A.nes").unwrap()["id"], first["id"]);
        let refused = add(2, "A.nes").unwrap_err();
        assert_eq!(refused.payload["active_rom_id"], 1);
        // One at a time: the next waits, and can be canceled before its turn.
        let second = add(3, "B.nes").unwrap();
        thread::sleep(Duration::from_millis(100));
        assert_eq!(status_of(&manager, &second["id"]), "queued");
        manager.cancel(second["id"].as_str().unwrap()).unwrap();
        wait_for(|| status_of(&manager, &first["id"]) == "done");
        let refused = add(2, "A.nes").unwrap_err();
        assert_eq!(refused.payload["existing_rom_id"], 1);
        assert_eq!(add(1, "A.nes").unwrap()["already"], true);
        assert!(!dir.join("roms/B.nes").exists());
        assert_eq!(manager.clear_finished(), 2);
    }

    #[test]
    fn two_servers_numbers_are_not_mixed_up_and_one_file_serves_both() {
        use crate::domain::state::Servers;
        let stub = stub_server(|_| (200, "x".into(), vec![b'x'; 256 * 1024], true));
        let dir = temp_dir("two-servers");
        let active = Arc::new(Mutex::new(("a".to_string(), "http://one".to_string())));
        let asked = active.clone();
        let ask = move || Servers {
            active: asked.lock().unwrap().clone(),
            ids: vec!["a".into(), "b".into()],
        };
        let state = Arc::new(StateStore::new(Some(dir.join("state.json"))).with_servers(ask));
        let manager =
            DownloadManager::new(state.clone(), None, Some(dir.join("transfers.json")), 2);
        let add = |id, file, size| {
            manager.add_rom(&rom_of(id, file, size), &mapping_of(&dir), client_of(&stub))
        };
        let size = 256 * 1024;
        let first = add(7, "A.nes", size).unwrap();
        *active.lock().unwrap() = ("b".into(), "http://two".into());
        // Game 7 here is another game, and not the one that is coming in.
        assert!(!manager.installing(7));
        assert_eq!(manager.list()[0]["rom_id"], 0);
        let second = add(7, "B.nes", size).unwrap();
        assert_ne!(first["id"], second["id"]);
        wait_for(|| {
            [&first, &second].map(|job| status_of(&manager, &job["id"])) == ["done", "done"]
        });
        assert!(text(&state.install_for(7).unwrap()["path"]).ends_with("B.nes"));

        // The first server's file: not written over by another game, and not
        // fetched again for the same one.
        let refused = add(9, "A.nes", size + 1).unwrap_err();
        assert_eq!(refused.payload["dest_conflict"], true);
        assert_eq!(add(9, "A.nes", size).unwrap()["already"], true);
        assert!(state.install_for(9).is_some());
        *active.lock().unwrap() = ("a".into(), "http://one".into());
        assert!(text(&state.install_for(7).unwrap()["path"]).ends_with("A.nes"));
        assert!(state.install_for(9).is_none());
    }

    #[test]
    fn a_game_noted_under_the_wrong_server_moves_to_its_own() {
        use crate::domain::state::Servers;
        let stub = stub_server(|_| (200, "x".into(), vec![b'x'; 4], true));
        let dir = temp_dir("wrong-server");
        fs::create_dir_all(dir.join("roms")).unwrap();
        let file = dir.join("roms/A.nes");
        fs::write(&file, "game").unwrap();
        let old = StateStore::new(Some(dir.join("state.json")));
        old.record_install(&rom_of(7, "A.nes", 4), file.to_str().unwrap(), 4, "nes");
        let active = Arc::new(Mutex::new("a"));
        let asked = active.clone();
        let ask = move || {
            let id = asked.lock().unwrap().to_string();
            let url = format!("http://{id}");
            Servers {
                active: (id, url),
                ids: vec!["a".into(), "b".into()],
            }
        };
        let state = Arc::new(StateStore::new(Some(dir.join("state.json"))).with_servers(ask));
        let manager = DownloadManager::new(state.clone(), None, None, 1);
        assert!(state.install_for(7).is_some());
        *active.lock().unwrap() = "b";
        let rom = rom_of(7, "A.nes", 4);
        let answer = manager.add_rom(&rom, &mapping_of(&dir), client_of(&stub));
        assert_eq!(answer.unwrap()["already"], true);
        assert!(state.install_for(7).is_some());
        *active.lock().unwrap() = "a";
        assert!(state.install_for(7).is_none());
    }

    #[test]
    fn a_broken_transfer_goes_on_where_it_stopped() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let base = format!("http://{}", listener.local_addr().unwrap());
        thread::spawn(move || {
            for stream in listener.incoming().flatten() {
                let mut stream = stream;
                let (head, _) = read_request(&mut stream);
                let range = head.lines().find_map(|line| {
                    line.to_lowercase()
                        .strip_prefix("range: ")
                        .map(str::to_string)
                });
                let answer = match range.as_deref() {
                    // The first try breaks off after four bytes.
                    None => "200 OK\r\nContent-Length: 10\r\n\r\n0123".to_string(),
                    Some("bytes=4-") => "206 Partial Content\r\nContent-Range: bytes 4-9/10\r\n\
                                         Content-Length: 6\r\n\r\n456789"
                        .to_string(),
                    Some(_) => "416 Range Not Satisfiable\r\nContent-Length: 0\r\n\r\n".to_string(),
                };
                let _ = stream.write_all(format!("HTTP/1.1 {answer}").as_bytes());
            }
        });
        let stub = Stub { base };
        let dir = temp_dir("resume");
        let manager = manager_at(&dir, 2);
        let rom = rom_of(1, "A.nes", 10);
        let add = || {
            manager
                .add_rom(&rom, &mapping_of(&dir), client_of(&stub))
                .unwrap()
        };
        let first = add();
        wait_for(|| status_of(&manager, &first["id"]) == "error");
        assert_eq!(fs::read(dir.join("roms/A.nes.part")).unwrap(), b"0123");
        let second = add();
        wait_for(|| status_of(&manager, &second["id"]) == "done");
        assert_eq!(fs::read(dir.join("roms/A.nes")).unwrap(), b"0123456789");
    }

    #[test]
    fn a_file_the_server_changed_is_fetched_from_its_start() {
        let at = |date: &str| http_date(date).unwrap().duration_since(UNIX_EPOCH).unwrap();
        assert_eq!(at("Wed, 23 Dec 2026 15:53:30 GMT").as_secs(), 1_798_041_210);
        assert_eq!(http_date("yesterday"), None);

        let changed = Arc::new(Mutex::new("Thu, 01 Jan 2026 00:00:00 GMT"));
        let stamp = changed.clone();
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let base = format!("http://{}", listener.local_addr().unwrap());
        thread::spawn(move || {
            for mut stream in listener.incoming().flatten() {
                let (head, _) = read_request(&mut stream);
                let from = if head.to_lowercase().contains("range: bytes=4-") {
                    4
                } else {
                    0
                };
                let range = format!("206 Partial Content\r\nContent-Range: bytes {from}-9/10");
                let status = if from > 0 { &range } else { "200 OK" };
                let _ = stream.write_all(
                    format!(
                        "HTTP/1.1 {status}\r\nLast-Modified: {}\r\nContent-Length: {}\r\n\r\n{}",
                        stamp.lock().unwrap(),
                        10 - from,
                        &"abcdefghij"[from..]
                    )
                    .as_bytes(),
                );
            }
        });
        let stub = Stub { base };
        let dir = temp_dir("changed");
        let manager = manager_at(&dir, 2);
        fs::create_dir_all(dir.join("roms")).unwrap();
        let fetch = |id: i64, name: &str| {
            fs::write(dir.join(format!("roms/{name}.part")), b"0123").unwrap();
            let rom = rom_of(id, name, 10);
            let job = manager
                .add_rom(&rom, &mapping_of(&dir), client_of(&stub))
                .unwrap();
            wait_for(|| status_of(&manager, &job["id"]) == "done");
            fs::read_to_string(dir.join("roms").join(name)).unwrap()
        };
        assert_eq!(fetch(1, "A.nes"), "0123efghij");
        *changed.lock().unwrap() = "Fri, 01 Jan 2100 00:00:00 GMT";
        assert_eq!(fetch(2, "B.nes"), "abcdefghij");
    }

    #[test]
    fn unfinished_jobs_wait_on_disk_for_the_next_run() {
        let stub = stub_server(|_| (200, "x".into(), vec![b'x'; 4 * 1024 * 1024], true));
        let dir = temp_dir("queue");
        let first = manager_at(&dir, 1);
        let rom = rom_of(5, "A.nes", 4 * 1024 * 1024);
        let job = first
            .add_rom(&rom, &mapping_of(&dir), client_of(&stub))
            .unwrap();
        wait_for(|| status_of(&first, &job["id"]) == "downloading");
        // The next run finds the file as this one left it.
        let later = temp_dir("queue-later");
        fs::copy(dir.join("transfers.json"), later.join("transfers.json")).unwrap();
        let next = manager_at(&later, 1);
        let left = next.left();
        assert_eq!(left[0]["rom_id"], 5);
        assert!(left[0].get("received").is_none());
        next.settle_left(left[0]["id"].as_str().unwrap());
        assert!(manager_at(&later, 1).left().is_empty());
        first.cancel(job["id"].as_str().unwrap()).unwrap();
    }

    #[test]
    fn a_canceled_job_does_not_wait_for_a_silent_server() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let stub = Stub {
            base: format!("http://{}", listener.local_addr().unwrap()),
        };
        let dir = temp_dir("silent");
        let manager = manager_at(&dir, 1);
        let add = |id, file| {
            let rom = rom_of(id, file, 10);
            manager
                .add_rom(&rom, &mapping_of(&dir), client_of(&stub))
                .unwrap()
        };
        let (first, second) = (add(1, "A.nes"), add(2, "B.nes"));
        wait_for(|| status_of(&manager, &first["id"]) == "downloading");
        manager.cancel(first["id"].as_str().unwrap()).unwrap();
        wait_for(|| status_of(&manager, &second["id"]) == "downloading");
    }

    #[test]
    fn an_archive_is_what_its_first_bytes_say() {
        let dir = temp_dir("magic");
        let file = |name: &str, bytes: &[u8]| {
            fs::write(dir.join(name), bytes).unwrap();
            is_zip(&dir.join(name))
        };
        assert!(file("a.7z", b"PK\x03\x04rest") && file("a.zip", b"PK\x05\x06"));
        assert!(!file("b.zip", b"7z\xbc\xaf\x27\x1c") && !file("c.zip", b"Rar!\x1a\x07"));
        // Nothing to go by but the name.
        assert!(file("d.zip", b"x") && !file("d.7z", b"x") && !is_zip(&dir.join("gone.rar")));
        let zip = make_zip(&[("Game.cue", b"FILE"), ("Game.bin", b"data")]);
        fs::write(dir.join("Game.7z"), zip).unwrap();
        assert!(holds_a_disc(&members(&dir.join("Game.7z")).unwrap()));
    }

    /// A 7z of one stored file holding "rom", under a name of 14 letters.
    fn stored_7z(name: &str) -> Vec<u8> {
        const SEVEN: &str = "377abcaf271c00048da2699603000000000000004a00000000000000e5dd76d1\
            726f6d0104060001090300070b01000101000c0300080a01a10f527900000501111f0047\
            0061006d0065002000280055005300410029002e0073006600630000001900150601002080a4810000";
        let mut bytes: Vec<u8> = (0..SEVEN.len() / 2)
            .map(|at| u8::from_str_radix(&SEVEN[at * 2..at * 2 + 2], 16).unwrap())
            .collect();
        let wide: Vec<u8> = name.encode_utf16().flat_map(u16::to_le_bytes).collect();
        let was: Vec<u8> = "Game (USA).sfc"
            .encode_utf16()
            .flat_map(u16::to_le_bytes)
            .collect();
        assert_eq!(wide.len(), was.len());
        let at = bytes.windows(was.len()).position(|part| part == was);
        bytes.splice(at.unwrap()..at.unwrap() + was.len(), wide);
        // The checksums of the header, and of the part that names it.
        let crc = |bytes: &[u8]| {
            let bit = |crc: u32, _| (crc >> 1) ^ (0xEDB8_8320 & (crc & 1).wrapping_neg());
            let sum = bytes
                .iter()
                .fold(!0u32, |crc, byte| (0..8).fold(crc ^ u32::from(*byte), bit));
            (!sum).to_le_bytes()
        };
        let header = crc(&bytes[35..]);
        bytes.splice(28..32, header);
        let start = crc(&bytes[12..32]);
        bytes.splice(8..12, start);
        bytes
    }

    #[test]
    fn a_7z_opens_without_any_tool() {
        let dir = temp_dir("seven");
        let (good, bad) = (dir.join("Game.zip"), dir.join("Bad.7z"));
        fs::write(&good, stored_7z("Game (USA).sfc")).unwrap();
        fs::write(&bad, stored_7z("../escape.sfc1")).unwrap();
        let listed = seven_zip_members(&good).unwrap();
        assert_eq!(listed, [("Game (USA).sfc".to_string(), 3)]);
        let unpack = |archive: &Path, cancel: bool| {
            let reader = open_seven_zip(archive).unwrap();
            extract_seven_zip(reader, &dir.join("out"), &AtomicBool::new(cancel))
        };
        assert!(matches!(unpack(&good, true), Err(Stop::Canceled)));
        assert!(!dir.join("out/Game (USA).sfc").exists());
        assert!(unpack(&good, false).is_ok());
        assert_eq!(fs::read(dir.join("out/Game (USA).sfc")).unwrap(), b"rom");
        assert!(matches!(unpack(&bad, false), Err(Stop::Failed(_))));
        assert!(!dir.join("escape.sfc1").exists());
        fs::write(&bad, b"Rar!\x1a\x07\x01\x00").unwrap();
        assert!(open_seven_zip(&bad).is_none() && seven_zip_members(&bad).is_none());
    }

    #[test]
    fn firmware_of_many_files_is_one_job_that_asks_only_for_the_rest() {
        let asked = Arc::new(Mutex::new(Vec::new()));
        let (seen, broken) = (asked.clone(), Arc::new(AtomicBool::new(true)));
        let fails = broken.clone();
        let stub = stub_server(move |target| {
            lock(&seen).push(target.to_string());
            let status = match fails.load(Ordering::SeqCst) && target.contains("c.nca") {
                true => 500,
                false => 200,
            };
            let kind = "application/octet-stream".to_string();
            (status, kind, b"1234".to_vec(), false)
        });
        let dir = temp_dir("firmware-set");
        let root = dir.join("bios").to_string_lossy().into_owned();
        let manager = manager_at(&dir, 2);
        let client =
            RomMClient::new(&stub.base, Some(json!({"mode": "none"})), true, None).unwrap();
        let platform = json!({"id": 3, "fs_slug": "switch"});
        let firmware = ["a.nca", "b.nca", "c.nca"].map(|name| {
            json!({"id": 1, "file_name": name, "file_path": "bios/switch", "file_size_bytes": 4})
        });
        let ask = || {
            manager
                .add_bios_set(&platform, "Switch firmware", &firmware, &root, &client)
                .unwrap()
        };
        let ended = |job: Value, status: &str| {
            wait_for(|| {
                let jobs = manager.list();
                let row = jobs.iter().find(|row| row["id"] == job["id"]).unwrap();
                row["status"] == status
            });
        };
        let first = ask().unwrap();
        assert_eq!(first["total"], 12);
        assert_eq!(first["name"], "Switch firmware");
        ended(first, "error");
        let folder = dir.join("bios/switch");
        assert!(folder.join("b.nca").is_file() && !folder.join("c.nca").exists());
        assert!(!folder.join("c.nca.part").exists());

        broken.store(false, Ordering::SeqCst);
        lock(&asked).clear();
        let second = ask().unwrap();
        assert_eq!(second["total"], 4);
        ended(second, "done");
        assert_eq!(lock(&asked).len(), 1);
        assert_eq!(fs::read(folder.join("c.nca")).unwrap(), b"1234");
        assert!(ask().is_none());
    }

    #[test]
    fn a_disc_tree_keeps_its_shape_and_no_member_leaves_the_folder() {
        let ps3 = |name: &str| holds_a_disc(&[(name.to_string(), 1)]);
        assert!(ps3("Game (USA)/PS3_GAME/USRDIR/EBOOT.BIN") && ps3("PS3_GAME\\PARAM.SFO"));
        assert!(!ps3("Game (USA)/PS3_GAME.txt"));
        let dir = temp_dir("shape");
        fs::create_dir_all(dir.join("a/PS3_GAME")).unwrap();
        unwrap_folder(&dir.join("a"));
        assert!(dir.join("a/PS3_GAME").is_dir());
        fs::create_dir_all(dir.join("b/Game")).unwrap();
        fs::write(dir.join("b/Game/Game.cue"), "x").unwrap();
        fs::write(dir.join("b/readme.txt"), "x").unwrap();
        unwrap_folder(&dir.join("b"));
        assert!(dir.join("b/Game.cue").is_file() && !dir.join("b/Game").exists());
        for name in ["../x", "a/../../x", "/etc/x", "a\\..\\x"] {
            assert!(safe_member(name).is_err(), "{name}");
        }
        assert_eq!(safe_member("a\\./b").unwrap(), Path::new("a").join("b"));
    }
}
