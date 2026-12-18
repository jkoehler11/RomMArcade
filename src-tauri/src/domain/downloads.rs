//! Download job runner, staging, archive extraction and cancellation.
//!
//! Ported from `rommarcade/downloads.py`.  The public job payload keeps the
//! same fields and the `progress` value the UI reads; a finished install is
//! recorded through `StateStore` so the Python service and the Rust shell
//! share one `state.json`.

use std::collections::HashMap;
use std::fs::{self, File};
use std::io::{Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{SystemTime, UNIX_EPOCH};

use serde_json::{json, Map, Value};

use crate::domain::naming::{bios_target, install_path, is_multi_file, rom_file, InstallError};
use crate::domain::romm::RomMClient;
use crate::domain::state::StateStore;

const ACTIVE_STATUSES: [&str; 4] = ["queued", "downloading", "verifying", "extracting"];
const DISC_ENTRY_ORDER: [&str; 9] = [
    ".m3u", ".cue", ".ccd", ".mds", ".gdi", ".toc", ".chd", ".iso", ".cso",
];
const ARCHIVE_EXTENSIONS: [&str; 3] = [".zip", ".7z", ".rar"];

fn now() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|duration| duration.as_secs_f64())
        .unwrap_or(0.0)
}

fn looks_like_html(header: &[u8]) -> bool {
    let text: Vec<u8> = header
        .iter()
        .map(|byte| byte.to_ascii_lowercase())
        .collect();
    let text = String::from_utf8_lossy(&text);
    let trimmed = text.trim_start();
    let head: String = trimmed.chars().take(512).collect();
    head.starts_with("<!doctype")
        || head.starts_with("<html")
        || head.contains("<title>just a moment")
}

fn extension_lower(name: &str) -> String {
    Path::new(name)
        .extension()
        .map(|ext| format!(".{}", ext.to_string_lossy().to_lowercase()))
        .unwrap_or_default()
}

fn is_archive(name: &str) -> bool {
    let extension = extension_lower(name);
    ARCHIVE_EXTENSIONS.contains(&extension.as_str())
}

fn is_zip_response(content_type: &str, file_name: &str) -> bool {
    content_type.to_lowercase().contains("zip") || file_name.to_lowercase().ends_with(".zip")
}

fn is_7z_response(content_type: &str, file_name: &str) -> bool {
    let kind = content_type.to_lowercase();
    file_name.to_lowercase().ends_with(".7z") || kind.contains("7z")
}

/// The member that names a disc (`.cue`, `.chd`, `.m3u`, ...) or "" for a
/// romset archive the emulator opens directly.
fn disc_entry_member(names: &[String]) -> String {
    let mut best = String::new();
    let mut best_rank = DISC_ENTRY_ORDER.len();
    for name in names {
        let suffix = extension_lower(name);
        if let Some(rank) = DISC_ENTRY_ORDER.iter().position(|item| *item == suffix) {
            if rank < best_rank {
                best = name.clone();
                best_rank = rank;
            }
        }
    }
    best
}

fn text(value: Option<&Value>) -> String {
    value.and_then(Value::as_str).unwrap_or("").to_string()
}

fn as_i64(value: Option<&Value>) -> i64 {
    match value {
        Some(Value::Number(number)) => number.as_i64().unwrap_or(0),
        Some(Value::String(text)) => text.trim().parse::<i64>().unwrap_or(0),
        Some(Value::Bool(true)) => 1,
        _ => 0,
    }
}

fn remove_path(path: &Path) {
    if path.is_dir() {
        let _ = fs::remove_dir_all(path);
    } else if path.exists() {
        let _ = fs::remove_file(path);
    }
}

/// Flatten one wrapper directory inside an extracted tree, like
/// `media.flatten_single_dir`.
fn flatten_single_dir(staging: &Path) {
    for _ in 0..8 {
        let Ok(entries) = fs::read_dir(staging) else {
            return;
        };
        let entries: Vec<fs::DirEntry> = entries.flatten().collect();
        if entries.len() != 1 || !entries[0].path().is_dir() {
            return;
        }
        let wrapper = entries[0].path();
        let Ok(inner) = fs::read_dir(&wrapper) else {
            return;
        };
        let inner: Vec<fs::DirEntry> = inner.flatten().collect();
        for entry in inner {
            let target = staging.join(entry.file_name());
            if fs::rename(entry.path(), &target).is_err() {
                return;
            }
        }
        let _ = fs::remove_dir(&wrapper);
    }
}

fn install_staging(staging: &Path, dest: &Path) -> std::io::Result<()> {
    flatten_single_dir(staging);
    fs::create_dir_all(dest)?;
    for entry in fs::read_dir(staging)? {
        let entry = entry?;
        let source = entry.path();
        let target = dest.join(entry.file_name());
        if target.exists() {
            remove_path(&target);
        }
        if fs::rename(&source, &target).is_err() {
            if source.is_dir() {
                copy_tree(&source, &target)?;
                remove_path(&source);
            } else {
                fs::copy(&source, &target)?;
                let _ = fs::remove_file(&source);
            }
        }
    }
    let _ = fs::remove_dir_all(staging);
    Ok(())
}

fn copy_tree(source: &Path, target: &Path) -> std::io::Result<()> {
    fs::create_dir_all(target)?;
    for entry in fs::read_dir(source)? {
        let entry = entry?;
        let path = entry.path();
        let dest = target.join(entry.file_name());
        if path.is_dir() {
            copy_tree(&path, &dest)?;
        } else {
            fs::copy(&path, &dest)?;
        }
    }
    Ok(())
}

fn zip_member_names(archive: &Path) -> Result<Vec<String>, String> {
    let file = File::open(archive).map_err(|error| format!("could not open archive: {error}"))?;
    let mut bundle = zip::ZipArchive::new(file)
        .map_err(|_| format!("{} is not a readable zip archive.", archive.display()))?;
    let mut names = Vec::new();
    for index in 0..bundle.len() {
        let member = bundle.by_index(index).map_err(|error| error.to_string())?;
        if !member.is_dir() {
            names.push(member.name().to_string());
        }
    }
    Ok(names)
}

fn extract_zip(archive: &Path, target: &Path, cancel: &AtomicBool) -> Result<(), String> {
    let file = File::open(archive).map_err(|error| format!("could not open archive: {error}"))?;
    let mut bundle =
        zip::ZipArchive::new(file).map_err(|error| format!("unreadable zip: {error}"))?;
    fs::create_dir_all(target).map_err(|error| error.to_string())?;
    for index in 0..bundle.len() {
        if cancel.load(Ordering::SeqCst) {
            return Err("canceled".to_string());
        }
        let mut member = bundle.by_index(index).map_err(|error| error.to_string())?;
        if member.is_dir() {
            continue;
        }
        let Some(enclosed) = member.enclosed_name() else {
            return Err("The server sent an archive with an unsafe path.".to_string());
        };
        let out_path = target.join(enclosed);
        if let Some(parent) = out_path.parent() {
            fs::create_dir_all(parent).map_err(|error| error.to_string())?;
        }
        let mut out = File::create(&out_path).map_err(|error| error.to_string())?;
        std::io::copy(&mut member, &mut out).map_err(|error| error.to_string())?;
    }
    Ok(())
}

/// Extract a 7z/rar archive through an installed extractor, as Python's
/// `media.extract_archive` does.  Returns `false` when no tool is available.
fn extract_external(archive: &Path, target: &Path) -> Result<bool, String> {
    fs::create_dir_all(target).map_err(|error| error.to_string())?;
    for tool in ["7z", "7za", "7zr"] {
        let output = std::process::Command::new(tool)
            .arg("x")
            .arg("-y")
            .arg(format!("-o{}", target.display()))
            .arg(archive)
            .output();
        if let Ok(output) = output {
            if output.status.success() {
                return Ok(true);
            }
            return Err(format!(
                "{} could not unpack {}: {}",
                tool,
                archive.display(),
                String::from_utf8_lossy(&output.stderr).trim()
            ));
        }
    }
    for tool in ["bsdtar", "tar"] {
        let output = std::process::Command::new(tool)
            .arg("-xf")
            .arg(archive)
            .arg("-C")
            .arg(target)
            .output();
        if let Ok(output) = output {
            if output.status.success() {
                return Ok(true);
            }
        }
    }
    Ok(false)
}

#[derive(Clone)]
pub struct DownloadManager {
    state: Arc<StateStore>,
    log_file: Option<PathBuf>,
    jobs: Arc<Mutex<HashMap<String, Value>>>,
    cancels: Arc<Mutex<HashMap<String, Arc<AtomicBool>>>>,
}

impl DownloadManager {
    pub fn new(state: Arc<StateStore>, log_file: Option<PathBuf>) -> Self {
        DownloadManager {
            state,
            log_file,
            jobs: Arc::new(Mutex::new(HashMap::new())),
            cancels: Arc::new(Mutex::new(HashMap::new())),
        }
    }

    fn log(&self, message: &str) {
        let Some(path) = &self.log_file else {
            return;
        };
        if let Some(parent) = path.parent() {
            let _ = fs::create_dir_all(parent);
        }
        if let Ok(mut handle) = fs::OpenOptions::new().create(true).append(true).open(path) {
            let _ = writeln!(handle, "{message}");
        }
    }

    fn cancel_flag(&self, job_id: &str) -> Option<Arc<AtomicBool>> {
        self.cancels
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
            .get(job_id)
            .cloned()
    }

    fn update(&self, job_id: &str, fields: Value) {
        let mut jobs = self
            .jobs
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        let Some(job) = jobs.get_mut(job_id).and_then(Value::as_object_mut) else {
            return;
        };
        let canceled = job.get("status").and_then(Value::as_str) == Some("canceled");
        if let Some(patch) = fields.as_object() {
            for (key, value) in patch {
                if canceled && key == "status" && value.as_str() != Some("canceled") {
                    continue;
                }
                job.insert(key.clone(), value.clone());
            }
        }
    }

    fn public(job: &Value) -> Value {
        let mut out = job.clone();
        let total = job.get("total").and_then(Value::as_f64).unwrap_or(0.0);
        let received = job.get("received").and_then(Value::as_f64).unwrap_or(0.0);
        let status = job.get("status").and_then(Value::as_str).unwrap_or("");
        let progress = if total > 0.0 {
            (received / total).clamp(0.0, 1.0)
        } else if status == "done" {
            1.0
        } else {
            0.0
        };
        out["progress"] = json!(progress);
        out
    }

    fn snapshot_job(&self, job_id: &str) -> Option<Value> {
        self.jobs
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
            .get(job_id)
            .map(Self::public)
    }

    pub fn list(&self) -> Vec<Value> {
        let jobs = self
            .jobs
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        let mut out: Vec<Value> = jobs.values().map(Self::public).collect();
        out.sort_by(|a, b| {
            let left = a.get("started_at").and_then(Value::as_f64).unwrap_or(0.0);
            let right = b.get("started_at").and_then(Value::as_f64).unwrap_or(0.0);
            right
                .partial_cmp(&left)
                .unwrap_or(std::cmp::Ordering::Equal)
        });
        out.truncate(50);
        out
    }

    pub fn active(&self) -> bool {
        self.jobs
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
            .values()
            .any(|job| {
                matches!(
                    job.get("status").and_then(Value::as_str),
                    Some("queued") | Some("downloading") | Some("extracting")
                )
            })
    }

    pub fn active_install_for(&self, rom_id: i64) -> Option<Value> {
        let jobs = self
            .jobs
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        let cancels = self
            .cancels
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        jobs.values()
            .find(|job| {
                let id = text(job.get("id"));
                let canceled = cancels
                    .get(&id)
                    .map(|flag| flag.load(Ordering::SeqCst))
                    .unwrap_or(false);
                job.get("kind").and_then(Value::as_str) == Some("rom")
                    && as_i64(job.get("rom_id")) == rom_id
                    && ACTIVE_STATUSES
                        .contains(&job.get("status").and_then(Value::as_str).unwrap_or(""))
                    && !canceled
            })
            .cloned()
    }

    pub fn clear_finished(&self) -> Vec<String> {
        let mut jobs = self
            .jobs
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        let removed: Vec<String> = jobs
            .iter()
            .filter(|(_, job)| {
                matches!(
                    job.get("status").and_then(Value::as_str),
                    Some("done") | Some("canceled")
                )
            })
            .map(|(id, _)| id.clone())
            .collect();
        for id in &removed {
            jobs.remove(id);
        }
        removed
    }

    /// Mark a job canceled immediately; its worker notices on the next chunk,
    /// removes partial files and exits without recording an install.
    pub fn cancel(&self, job_id: &str) -> Option<Value> {
        let flag = self.cancel_flag(job_id);
        if let Some(flag) = &flag {
            flag.store(true, Ordering::SeqCst);
        }
        let mut jobs = self
            .jobs
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        let job = jobs.get_mut(job_id)?;
        let map = job.as_object_mut()?;
        let status = map.get("status").and_then(Value::as_str).unwrap_or("");
        if ACTIVE_STATUSES.contains(&status) {
            map.insert("status".to_string(), json!("canceled"));
            map.insert("finished_at".to_string(), json!(now()));
            map.insert("speed".to_string(), json!(0.0));
        }
        Some(Self::public(job))
    }

    fn new_job(
        &self,
        kind: &str,
        name: &str,
        platform: &str,
        dest: &str,
        total: i64,
        extra: Map<String, Value>,
    ) -> String {
        let id = format!("j-{}", &uuid::Uuid::new_v4().simple().to_string()[..10]);
        let mut job = Map::new();
        job.insert("id".to_string(), json!(id));
        job.insert("kind".to_string(), json!(kind));
        job.insert("name".to_string(), json!(name));
        job.insert("platform".to_string(), json!(platform));
        job.insert("dest".to_string(), json!(dest));
        job.insert("total".to_string(), json!(total.max(0)));
        job.insert("received".to_string(), json!(0));
        job.insert("status".to_string(), json!("queued"));
        job.insert("error".to_string(), json!(""));
        job.insert("started_at".to_string(), json!(now()));
        job.insert("finished_at".to_string(), Value::Null);
        job.insert("speed".to_string(), json!(0.0));
        for (key, value) in extra {
            job.insert(key, value);
        }
        self.jobs
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
            .insert(id.clone(), Value::Object(job));
        self.cancels
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
            .insert(id.clone(), Arc::new(AtomicBool::new(false)));
        id
    }

    /// Queue one game install; the same ROM already installing shares its job.
    pub fn enqueue_rom(
        &self,
        rom: &Value,
        mapping: &Value,
        client: RomMClient,
    ) -> Result<Value, InstallError> {
        let target = install_path(rom, mapping)?;
        let rom_id = as_i64(rom.get("id"));
        if let Some(active) = self.active_install_for(rom_id) {
            let mut shared = active;
            shared["shared"] = json!(true);
            return Ok(shared);
        }
        if let Some(existing) = self.state.install_for(rom_id) {
            let path = text(existing.get("path"));
            if !path.is_empty() && Path::new(&path).exists() {
                let size = as_i64(existing.get("size"));
                return Ok(json!({
                    "id": format!("already-{rom_id}"),
                    "kind": "rom",
                    "rom_id": rom_id,
                    "name": text(rom.get("name")),
                    "platform": text(mapping.get("platform")),
                    "dest": path,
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
        }
        let size = as_i64(rom.get("fs_size_bytes")).max(as_i64(rom.get("size")));
        let mut extra = Map::new();
        extra.insert("rom_id".to_string(), json!(rom_id));
        let id = self.new_job(
            "rom",
            &text(rom.get("name")),
            &text(mapping.get("platform")),
            &target,
            size,
            extra,
        );
        let this = self.clone();
        let job_id = id.clone();
        let rom = rom.clone();
        let mapping = mapping.clone();
        thread::spawn(move || this.run_rom(&job_id, &rom, &mapping, client));
        Ok(self.snapshot_job(&id).unwrap_or(Value::Null))
    }

    /// Queue one BIOS file into the EmuDeck BIOS root.
    pub fn enqueue_firmware(
        &self,
        platform_slug: &str,
        item: &Value,
        bios_root: &str,
        client: RomMClient,
    ) -> Result<Value, InstallError> {
        if bios_root.is_empty() {
            return Err(InstallError::new(
                "No BIOS folder is set on this machine. Choose where games should be stored first.",
            ));
        }
        let dest = bios_target(item, bios_root);
        let total = as_i64(item.get("file_size_bytes"));
        let mut extra = Map::new();
        extra.insert("firmware_id".to_string(), json!(as_i64(item.get("id"))));
        extra.insert("platform_id".to_string(), json!(0));
        extra.insert("bios_root".to_string(), json!(bios_root));
        let id = self.new_job(
            "bios",
            &text(item.get("file_name")),
            platform_slug,
            &dest,
            total,
            extra,
        );
        let this = self.clone();
        let job_id = id.clone();
        let item = item.clone();
        thread::spawn(move || this.run_firmware(&job_id, &item, client));
        Ok(self.snapshot_job(&id).unwrap_or(Value::Null))
    }

    fn cleanup_partials(&self, dest: &str) {
        if dest.is_empty() {
            return;
        }
        let suffixes = [
            ".part",
            ".download.zip",
            ".download.zip.part",
            ".download.7z",
            ".download.7z.part",
            ".extracting",
        ];
        for suffix in suffixes {
            remove_path(Path::new(&format!("{dest}{suffix}")));
        }
        if is_archive(dest) {
            let stem = Path::new(dest)
                .with_extension("")
                .to_string_lossy()
                .to_string();
            remove_path(Path::new(&format!("{stem}.extracting")));
        }
    }

    fn run_rom(&self, job_id: &str, rom: &Value, mapping: &Value, client: RomMClient) {
        let Some(flag) = self.cancel_flag(job_id) else {
            return;
        };
        let dest = self
            .snapshot_job(job_id)
            .map(|job| text(job.get("dest")))
            .unwrap_or_default();
        let result = self.download_rom_into(job_id, &dest, rom, &client, &flag);
        match result {
            Ok(received) => {
                if flag.load(Ordering::SeqCst) {
                    self.cleanup_partials(&dest);
                    self.update(
                        job_id,
                        json!({"status": "canceled", "finished_at": now(), "speed": 0.0}),
                    );
                    return;
                }
                let size = as_i64(rom.get("fs_size_bytes"))
                    .max(as_i64(rom.get("size")))
                    .max(received);
                self.state
                    .record_install(rom, &dest, size, &text(mapping.get("platform")));
                self.log(&format!(
                    "installed rom {} {:?} -> {dest}",
                    as_i64(rom.get("id")),
                    text(rom.get("name"))
                ));
                self.update(
                    job_id,
                    json!({
                        "status": "done",
                        "received": received,
                        "finished_at": now(),
                        "speed": 0.0
                    }),
                );
            }
            Err(DownloadError::Canceled) => {
                self.cleanup_partials(&dest);
                self.update(
                    job_id,
                    json!({
                        "status": "canceled",
                        "finished_at": now(),
                        "speed": 0.0
                    }),
                );
            }
            Err(DownloadError::Failed(message)) => {
                self.cleanup_partials(&dest);
                self.log(&format!("job {job_id} failed: {message}"));
                self.update(
                    job_id,
                    json!({
                        "status": "error",
                        "error": message,
                        "finished_at": now(),
                        "speed": 0.0
                    }),
                );
            }
        }
    }

    fn run_firmware(&self, job_id: &str, item: &Value, client: RomMClient) {
        let Some(flag) = self.cancel_flag(job_id) else {
            return;
        };
        let Some(job) = self.snapshot_job(job_id) else {
            return;
        };
        let dest = text(job.get("dest"));
        let result = self.download_firmware_into(job_id, &dest, item, &client, &flag);
        match result {
            Ok(received) => {
                if flag.load(Ordering::SeqCst) {
                    self.cleanup_partials(&dest);
                    self.update(
                        job_id,
                        json!({"status": "canceled", "finished_at": now(), "speed": 0.0}),
                    );
                    return;
                }
                self.update(
                    job_id,
                    json!({
                        "status": "done",
                        "received": received,
                        "finished_at": now(),
                        "speed": 0.0
                    }),
                );
            }
            Err(DownloadError::Canceled) => {
                self.cleanup_partials(&dest);
                self.update(
                    job_id,
                    json!({"status": "canceled", "finished_at": now(), "speed": 0.0}),
                );
            }
            Err(DownloadError::Failed(message)) => {
                self.cleanup_partials(&dest);
                self.update(
                    job_id,
                    json!({
                        "status": "error",
                        "error": message,
                        "finished_at": now(),
                        "speed": 0.0
                    }),
                );
            }
        }
    }

    fn download_rom_into(
        &self,
        job_id: &str,
        dest: &str,
        rom: &Value,
        client: &RomMClient,
        cancel: &AtomicBool,
    ) -> Result<i64, DownloadError> {
        let rom_id = as_i64(rom.get("id"));
        let file_name = rom_file(rom)
            .and_then(|file| {
                file.get("file_name")
                    .and_then(Value::as_str)
                    .map(str::to_string)
            })
            .filter(|name| !name.is_empty())
            .or_else(|| {
                let name = text(rom.get("fs_name"));
                if name.is_empty() {
                    None
                } else {
                    Some(name)
                }
            })
            .ok_or_else(|| {
                DownloadError::Failed("The server did not name a file for this game.".to_string())
            })?;
        let parent = Path::new(dest)
            .parent()
            .map(Path::to_path_buf)
            .unwrap_or_else(|| PathBuf::from("."));
        fs::create_dir_all(&parent).map_err(|error| DownloadError::Failed(error.to_string()))?;
        if cancel.load(Ordering::SeqCst) {
            return Err(DownloadError::Canceled);
        }
        self.update(job_id, json!({"status": "downloading"}));
        let response = client
            .open_content(rom_id, &file_name, 0)
            .map_err(|error| DownloadError::Failed(error.message))?;
        let content_type = response
            .headers()
            .get("content-type")
            .and_then(|value| value.to_str().ok())
            .unwrap_or("")
            .to_string();
        let zip = is_zip_response(&content_type, &file_name);
        let seven = is_7z_response(&content_type, &file_name);
        if is_multi_file(rom) && zip {
            let archive = PathBuf::from(format!("{dest}.download.zip"));
            self.download_file(job_id, response, &archive, cancel, 0)?;
            if cancel.load(Ordering::SeqCst) {
                return Err(DownloadError::Canceled);
            }
            self.update(job_id, json!({"status": "extracting"}));
            let staging = PathBuf::from(format!("{dest}.extracting"));
            remove_path(&staging);
            if let Err(message) = extract_zip(&archive, &staging, cancel) {
                let _ = fs::remove_file(&archive);
                if cancel.load(Ordering::SeqCst) || message == "canceled" {
                    return Err(DownloadError::Canceled);
                }
                return Err(DownloadError::Failed(message));
            }
            let _ = fs::remove_file(&archive);
            install_staging(&staging, Path::new(dest))
                .map_err(|error| DownloadError::Failed(error.to_string()))?;
            let received = self
                .snapshot_job(job_id)
                .map(|job| as_i64(job.get("received")))
                .unwrap_or(0);
            return Ok(received);
        }
        if zip || seven {
            let kind = if zip { "zip" } else { "7z" };
            let archive = PathBuf::from(format!("{dest}.download.{kind}"));
            self.download_file(job_id, response, &archive, cancel, 0)?;
            if cancel.load(Ordering::SeqCst) {
                return Err(DownloadError::Canceled);
            }
            // A single-file archive stays the delivered archive unless it is a
            // disc dump (cue/chd/m3u inside) that an emulator cannot mount.
            let disc = if zip {
                zip_member_names(&archive)
                    .map(|names| !disc_entry_member(&names).is_empty())
                    .unwrap_or(false)
            } else {
                // 7z listings need an external tool; treat it as an archive the
                // emulator may still open directly unless extraction succeeds.
                false
            };
            if is_multi_file(rom) || !disc {
                if Path::new(dest).exists() {
                    remove_path(Path::new(dest));
                }
                fs::rename(&archive, dest)
                    .map_err(|error| DownloadError::Failed(error.to_string()))?;
                return Ok(as_i64(
                    self.snapshot_job(job_id)
                        .as_ref()
                        .and_then(|job| job.get("received")),
                ));
            }
            let target = if is_archive(dest) {
                Path::new(dest)
                    .with_extension("")
                    .to_string_lossy()
                    .to_string()
            } else {
                dest.to_string()
            };
            self.update(job_id, json!({"status": "extracting"}));
            let staging = PathBuf::from(format!("{target}.extracting"));
            remove_path(&staging);
            if zip {
                if let Err(message) = extract_zip(&archive, &staging, cancel) {
                    if cancel.load(Ordering::SeqCst) || message == "canceled" {
                        return Err(DownloadError::Canceled);
                    }
                    let _ = fs::rename(&archive, dest);
                    return Err(DownloadError::Failed(message));
                }
            } else {
                match extract_external(&archive, &staging) {
                    Ok(true) => {}
                    Ok(false) => {
                        let _ = fs::rename(&archive, dest);
                        return Ok(as_i64(
                            self.snapshot_job(job_id)
                                .as_ref()
                                .and_then(|job| job.get("received")),
                        ));
                    }
                    Err(message) => {
                        remove_path(&staging);
                        let _ = fs::rename(&archive, dest);
                        return Err(DownloadError::Failed(message));
                    }
                }
            }
            if cancel.load(Ordering::SeqCst) {
                return Err(DownloadError::Canceled);
            }
            let _ = fs::remove_file(&archive);
            install_staging(&staging, Path::new(&target))
                .map_err(|error| DownloadError::Failed(error.to_string()))?;
            let received = self
                .snapshot_job(job_id)
                .map(|job| as_i64(job.get("received")))
                .unwrap_or(0);
            return Ok(received);
        }
        self.download_file(job_id, response, Path::new(dest), cancel, 0)?;
        if cancel.load(Ordering::SeqCst) {
            return Err(DownloadError::Canceled);
        }
        Ok(self
            .snapshot_job(job_id)
            .map(|job| as_i64(job.get("received")))
            .unwrap_or(0))
    }

    fn download_firmware_into(
        &self,
        job_id: &str,
        dest: &str,
        item: &Value,
        client: &RomMClient,
        cancel: &AtomicBool,
    ) -> Result<i64, DownloadError> {
        let parent = Path::new(dest)
            .parent()
            .map(Path::to_path_buf)
            .unwrap_or_else(|| PathBuf::from("."));
        fs::create_dir_all(&parent).map_err(|error| DownloadError::Failed(error.to_string()))?;
        if cancel.load(Ordering::SeqCst) {
            return Err(DownloadError::Canceled);
        }
        self.update(job_id, json!({"status": "downloading"}));
        let response = client
            .open_firmware(as_i64(item.get("id")), &text(item.get("file_name")))
            .map_err(|error| DownloadError::Failed(error.message))?;
        self.download_file(job_id, response, Path::new(dest), cancel, 0)?;
        if cancel.load(Ordering::SeqCst) {
            return Err(DownloadError::Canceled);
        }
        Ok(as_i64(item.get("file_size_bytes")))
    }

    /// Stream one response to `dest` through a `.part`, checking the length
    /// and refusing an HTML challenge page.  `job_id` is "" for firmware.
    fn download_file(
        &self,
        job_id: &str,
        response: reqwest::blocking::Response,
        dest: &Path,
        cancel: &AtomicBool,
        offset: u64,
    ) -> Result<(), DownloadError> {
        let status = response.status();
        let header_total = response
            .headers()
            .get("content-length")
            .and_then(|value| value.to_str().ok())
            .and_then(|value| value.trim().parse::<i64>().ok())
            .unwrap_or(0);
        let resumed = offset > 0 && status == reqwest::StatusCode::PARTIAL_CONTENT;
        let mut received = if resumed { offset as i64 } else { 0 };
        if !job_id.is_empty() && header_total > 0 {
            self.update(job_id, json!({"total": received + header_total}));
        }
        let mut part_path = dest.as_os_str().to_os_string();
        part_path.push(".part");
        let part = PathBuf::from(part_path);
        if let Some(parent) = part.parent() {
            fs::create_dir_all(parent).map_err(|error| DownloadError::Failed(error.to_string()))?;
        }
        let mut file = if resumed {
            let mut existing = fs::OpenOptions::new()
                .create(true)
                .append(true)
                .open(&part)
                .map_err(|error| DownloadError::Failed(error.to_string()))?;
            let _ = existing.seek(SeekFrom::End(0));
            existing
        } else {
            File::create(&part).map_err(|error| DownloadError::Failed(error.to_string()))?
        };
        let started = now();
        let mut last_emit = started;
        let mut reader = response;
        let mut buffer = vec![0u8; 256 * 1024];
        loop {
            if cancel.load(Ordering::SeqCst) {
                return Err(DownloadError::Canceled);
            }
            let read = match reader.read(&mut buffer) {
                Ok(read) => read,
                Err(error) => {
                    if cancel.load(Ordering::SeqCst) {
                        return Err(DownloadError::Canceled);
                    }
                    return Err(DownloadError::Failed(error.to_string()));
                }
            };
            if read == 0 {
                break;
            }
            file.write_all(&buffer[..read])
                .map_err(|error| DownloadError::Failed(error.to_string()))?;
            received += read as i64;
            let current = now();
            if !job_id.is_empty() && current - last_emit > 0.15 {
                let speed = (received - if resumed { offset as i64 } else { 0 }) as f64
                    / (current - started).max(0.001);
                self.update(job_id, json!({"received": received, "speed": speed}));
                last_emit = current;
            }
        }
        if cancel.load(Ordering::SeqCst) {
            return Err(DownloadError::Canceled);
        }
        file.flush()
            .map_err(|error| DownloadError::Failed(error.to_string()))?;
        let _ = file.sync_all();
        drop(file);
        if header_total > 0 {
            let expected = if resumed {
                offset as i64 + header_total
            } else {
                header_total
            };
            if received != expected {
                let _ = fs::remove_file(&part);
                return Err(DownloadError::Failed(format!(
                    "The download stopped early ({received} of {expected} bytes); nothing was installed."
                )));
            }
        }
        let mut head = [0u8; 512];
        if let Ok(mut handle) = File::open(&part) {
            let read = handle.read(&mut head).unwrap_or(0);
            if looks_like_html(&head[..read]) {
                let _ = fs::remove_file(&part);
                return Err(DownloadError::Failed(
                    "The server returned a web page instead of the file. Check this ROM or BIOS on the server, then try again.".to_string(),
                ));
            }
        }
        if dest.exists() && dest.is_dir() {
            remove_path(dest);
        }
        if let Some(parent) = dest.parent() {
            let _ = fs::create_dir_all(parent);
        }
        fs::rename(&part, dest).map_err(|error| DownloadError::Failed(error.to_string()))?;
        if !job_id.is_empty() {
            self.update(job_id, json!({"received": received, "speed": 0.0}));
        }
        Ok(())
    }
}

enum DownloadError {
    Canceled,
    Failed(String),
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
        let manager = DownloadManager::new(state.clone(), Some(dir.join("log.txt")));
        let client =
            RomMClient::new(&stub.base, Some(json!({"mode": "none"})), true, None).unwrap();
        let rom = json!({
            "id": 7, "name": "Mario", "fs_name": "Mario.nes", "fs_size_bytes": expected.len(),
            "files": [{"file_name": "Mario.nes", "is_top_level": true, "category": "game"}]
        });
        let mapping = json!({"path": dir.join("roms/nes").to_string_lossy(), "platform": "nes"});
        let job = manager.enqueue_rom(&rom, &mapping, client).unwrap();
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
        let manager = DownloadManager::new(state.clone(), None);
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
        let job = manager.enqueue_rom(&rom, &mapping, client).unwrap();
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
        let manager = DownloadManager::new(state.clone(), None);
        let client =
            RomMClient::new(&stub.base, Some(json!({"mode": "none"})), true, None).unwrap();
        let rom = json!({
            "id": 13, "name": "Fake", "fs_name": "Fake.zip", "fs_size_bytes": 52,
            "files": [{"file_name": "Fake.zip", "is_top_level": true, "category": "game"}]
        });
        let mapping = json!({"path": dir.join("roms/nes").to_string_lossy(), "platform": "nes"});
        let job = manager.enqueue_rom(&rom, &mapping, client).unwrap();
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
        let manager = DownloadManager::new(state.clone(), None);
        let client =
            RomMClient::new(&stub.base, Some(json!({"mode": "none"})), true, None).unwrap();
        let rom = json!({
            "id": 17, "name": "Slow", "fs_name": "Slow.nes", "fs_size_bytes": body.len(),
            "files": [{"file_name": "Slow.nes", "is_top_level": true, "category": "game"}]
        });
        let mapping = json!({"path": dir.join("roms/nes").to_string_lossy(), "platform": "nes"});
        let job = manager.enqueue_rom(&rom, &mapping, client).unwrap();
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
        wait_for(|| {
            !manager.cancel_flag(&id).unwrap().load(Ordering::SeqCst)
                || manager
                    .list()
                    .iter()
                    .all(|job| job["status"] != json!("downloading"))
        });
        thread::sleep(std::time::Duration::from_millis(150));
        assert!(!dir.join("roms/nes/Slow.nes").exists());
        assert!(!dir.join("roms/nes/Slow.nes.part").exists());
        assert!(state.install_for(17).is_none());
    }
}
