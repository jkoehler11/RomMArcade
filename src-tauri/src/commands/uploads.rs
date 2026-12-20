//! Files from this computer into RomM: games and BIOS files, sent on as the
//! browser hands them over, and the scans that make RomM list them.

use std::collections::HashMap;
use std::io::Read;
use std::path::Path;
use std::sync::{Arc, Mutex, PoisonError};
use std::time::{Duration, Instant};

use serde_json::{json, Value};

use super::core::{
    active_client, firmware_action_error, firmware_list, int_of, or_empty, resolve_platform_row,
    CommandError, CoreState,
};
use super::emulation::away;
use crate::domain::romm::{RomMClient, RomMError};

const CHUNK: u64 = 16 * 1024 * 1024;
const ROM_LIMIT: u64 = 512 * 1024 * 1024 * 1024;
const FIRMWARE_LIMIT: u64 = 2 * 1024 * 1024 * 1024;
const SCAN_WATCH: Duration = Duration::from_secs(3);
/// A scan that says nothing for this long no longer holds up the next one.
const SCAN_LEASE: Duration = Duration::from_secs(900);

struct Scan {
    task: String,
    since: Instant,
    /// Another file landed while this scan ran, which may have missed it.
    again: bool,
}

/// One scan per platform at a time: two that overlap can each add the same
/// new file as a game of its own (#538).
#[derive(Default)]
pub struct UploadState {
    scans: Mutex<HashMap<i64, Scan>>,
}

fn already_there(error: &RomMError) -> bool {
    error.status == 400 && error.message.to_lowercase().contains("already exists")
}

struct Target {
    client: RomMClient,
    platform: i64,
    name: String,
    size: u64,
    chunks: u64,
}

impl Target {
    fn new(core: &CoreState, key: &str, name: &str, size: u64) -> Result<Self, CommandError> {
        let client = active_client(core.status.config())?;
        let row = resolve_platform_row(&client, key)?
            .ok_or_else(|| CommandError::new(404, "That platform is not in RomM."))?;
        let name = name.rsplit(['/', '\\']).next().unwrap_or("").trim();
        if matches!(name, "" | "." | "..") {
            return Err(CommandError::new(400, "A file name is required."));
        }
        Ok(Target {
            platform: int_of(row.get("id")),
            name: name.to_string(),
            size,
            chunks: size.div_ceil(CHUNK),
            client,
        })
    }

    /// RomM refuses a name the platform folder already has, before any bytes.
    fn start(&self) -> Result<String, RomMError> {
        let client = &self.client;
        client.upload_start(self.platform, &self.name, self.size, self.chunks)
    }

    /// Whether the file is in RomM, asked the only way it answers.
    fn landed(&self) -> bool {
        match self.start() {
            Ok(id) => {
                self.client.upload_cancel(&id);
                false
            }
            Err(error) => already_there(&error),
        }
    }
}

/// Ask for a quick scan of one platform, or join the one that is running.
/// Answers the task's id, and why there is none.
fn scan(core: &Arc<CoreState>, client: &RomMClient, platform: i64) -> (String, String) {
    let mut scans = core
        .uploads
        .scans
        .lock()
        .unwrap_or_else(PoisonError::into_inner);
    if let Some(running) = scans.get_mut(&platform) {
        if running.since.elapsed() < SCAN_LEASE {
            running.again = true;
            return (running.task.clone(), String::new());
        }
    }
    let task = match client.scan_platform(platform) {
        Ok(answer) => or_empty(answer.get("task_id")),
        Err(error) => return (String::new(), error.message),
    };
    if !task.is_empty() {
        let running = Scan {
            task: task.clone(),
            since: Instant::now(),
            again: false,
        };
        scans.insert(platform, running);
        let (core, task) = (core.clone(), task.clone());
        std::thread::spawn(move || watch(&core, platform, &task));
    }
    (task, String::new())
}

/// RomM lists a new file only once its scan is done: the lists read before
/// that are out of date.
fn watch(core: &Arc<CoreState>, platform: i64, task: &str) {
    let began = Instant::now();
    let done = loop {
        if began.elapsed() > SCAN_LEASE {
            break false;
        }
        std::thread::sleep(SCAN_WATCH);
        let status = active_client(core.status.config())
            .ok()
            .and_then(|client| client.task(task).ok())
            .map(|answer| or_empty(answer.get("status")).to_lowercase());
        if matches!(
            status.as_deref().map(str::trim),
            Some("finished" | "failed" | "stopped" | "canceled" | "cancelled" | "error")
        ) {
            break true;
        }
    };
    let mut scans = core
        .uploads
        .scans
        .lock()
        .unwrap_or_else(PoisonError::into_inner);
    let mine = scans.get(&platform).is_some_and(|scan| scan.task == task);
    let again = mine && scans.remove(&platform).is_some_and(|scan| scan.again);
    drop(scans);
    if !done {
        return;
    }
    forget_lists(core);
    if again {
        if let Ok(client) = active_client(core.status.config()) {
            scan(core, &client, platform);
        }
    }
}

pub(super) fn forget_lists(core: &CoreState) {
    core.shelf.forget();
    core.platforms.forget();
    core.search.forget();
}

/// `GET /api/platforms/{x}/upload`: whether RomM already holds this name,
/// before the browser sends a byte.
pub fn check_from(
    core: &Arc<CoreState>,
    platform: &str,
    name: &str,
    size: u64,
) -> Result<Value, CommandError> {
    let target = Target::new(core, platform, name, size)?;
    match target.start() {
        Ok(id) => {
            target.client.upload_cancel(&id);
            Ok(json!({"file": target.name, "exists": false}))
        }
        Err(error) if already_there(&error) => {
            let (task, error) = scan(core, &target.client, target.platform);
            Ok(json!({
                "file": target.name,
                "exists": true,
                "scanned": error.is_empty(),
                "scan_error": error,
                "scan_task": task,
            }))
        }
        Err(error) => Err(CommandError::from_romm(error)),
    }
}

fn check_length(length: u64, limit: u64, too_large: &str) -> Result<(), CommandError> {
    if length == 0 {
        return Err(CommandError::new(
            411,
            "The upload must be sent with a Content-Length.",
        ));
    }
    if length > limit {
        return Err(CommandError::new(413, too_large));
    }
    Ok(())
}

fn cut_short() -> CommandError {
    CommandError::new(400, "The upload ended before the whole file arrived.")
}

/// `POST /api/platforms/{x}/upload`: each piece goes to RomM as it is read,
/// so a whole disc is never in memory or on this disk.
pub fn receive_rom(
    core: &Arc<CoreState>,
    platform: &str,
    name: &str,
    folder: &str,
    length: u64,
    reader: &mut dyn Read,
) -> Result<Value, CommandError> {
    if name.trim().is_empty() {
        return Err(CommandError::new(400, "A file name (?name=) is required."));
    }
    check_length(
        length,
        ROM_LIMIT,
        "That file is larger than RomMArcade will upload.",
    )?;
    let target = Target::new(core, platform, name, length)?;
    let client = &target.client;
    let mut sent = 0;
    let present = match target.start() {
        Ok(id) => {
            let moved = send_pieces(&target, &id, reader, &mut sent);
            if let Err(error) = moved {
                client.upload_cancel(&id);
                return Err(error);
            }
            match client.upload_complete(&id) {
                Ok(()) => false,
                // RomM joins the pieces here, which for a big file can outlive
                // a proxy's patience and still succeed.
                Err(_) if target.landed() => true,
                Err(error) => {
                    client.upload_cancel(&id);
                    return Err(CommandError::from_romm(error));
                }
            }
        }
        Err(error) if already_there(&error) => true,
        Err(error) => return Err(CommandError::from_romm(error)),
    };
    let (task, error) = scan(core, client, target.platform);
    forget_lists(core);
    Ok(json!({
        "file": target.name,
        "bytes": sent,
        "platform": platform,
        "platform_id": target.platform,
        "folder": folder,
        "already_present": present,
        "scanned": error.is_empty(),
        "scan_error": error,
        "scan_task": task,
        "version": env!("CARGO_PKG_VERSION"),
    }))
}

fn send_pieces(
    target: &Target,
    id: &str,
    reader: &mut dyn Read,
    sent: &mut u64,
) -> Result<(), CommandError> {
    // RomM expects equal pieces, with only the last one shorter.
    let piece = target.size.div_ceil(target.chunks);
    for index in 0..target.chunks {
        let wanted = piece.min(target.size - *sent);
        let mut data = Vec::with_capacity(wanted as usize);
        let read = (&mut *reader).take(wanted).read_to_end(&mut data);
        if read.is_err() || data.len() as u64 != wanted {
            return Err(cut_short());
        }
        target
            .client
            .upload_chunk(id, index, data)
            .map_err(|error| match error.status {
                0 => CommandError::new(
                    400,
                    "The connection to RomM dropped before the file finished uploading. \
                     Nothing was saved - try again.",
                ),
                _ => CommandError::from_romm(error),
            })?;
        *sent += wanted;
    }
    Ok(())
}

/// `POST /api/firmware/upload-stream`: a BIOS file, kept here until it is
/// whole because RomM takes it as one part.
pub fn receive_firmware(
    core: &CoreState,
    platform: i64,
    name: &str,
    length: u64,
    reader: &mut dyn Read,
) -> Result<Value, CommandError> {
    let name = name.trim();
    if name.is_empty() || platform <= 0 {
        return Err(CommandError::new(
            400,
            "A file name (?name=) and platform (?platform_id=) are required.",
        ));
    }
    check_length(
        length,
        FIRMWARE_LIMIT,
        "That BIOS file is larger than 2 GB.",
    )?;
    let spool = std::env::temp_dir().join(format!(
        "rommarcade-firmware-{}.upload",
        uuid::Uuid::new_v4().simple()
    ));
    let answer = (|| {
        let copied = std::fs::File::create(&spool)
            .and_then(|mut file| std::io::copy(&mut reader.take(length), &mut file))
            .map_err(|error| {
                let message = format!("The BIOS file could not be stored for upload: {error}");
                CommandError::new(500, message)
            })?;
        if copied < length {
            return Err(cut_short());
        }
        send_firmware(core, platform, name, &spool)
    })();
    let _ = std::fs::remove_file(&spool);
    answer
}

/// A BIOS file on this disk into RomM, and RomM's list after it.
pub fn send_firmware(
    core: &CoreState,
    platform: i64,
    name: &str,
    path: &Path,
) -> Result<Value, CommandError> {
    let size = std::fs::metadata(path).map(|meta| meta.len());
    let refuse = |message: &str| Err(CommandError::new(400, message));
    match size {
        Err(_) => return refuse("That BIOS file could not be read."),
        Ok(0) => return refuse("That BIOS file is empty."),
        Ok(size) if size > FIRMWARE_LIMIT => return refuse("That BIOS file is larger than 2 GB."),
        Ok(_) => {}
    }
    let client = active_client(core.status.config())?;
    let uploaded = client
        .upload_firmware_file(platform, name, path)
        .map_err(|error| firmware_action_error("upload", error))?;
    let firmware = firmware_list(core, &client, platform)?;
    Ok(json!({"uploaded": uploaded, "firmware": firmware}))
}

#[tauri::command]
pub async fn core_upload_check(
    core: tauri::State<'_, Arc<CoreState>>,
    platform: String,
    name: String,
    size: u64,
) -> Result<Value, CommandError> {
    away(core, move |core| check_from(core, &platform, &name, size)).await
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::commands::core::tests::{core_for, stub_log, temp_dir};

    fn exists() -> (u16, Value) {
        (400, json!({"detail": "File Beta.nes already exists"}))
    }

    fn platforms() -> (u16, Value) {
        (200, json!([{"id": 4, "slug": "nes", "fs_slug": "nes"}]))
    }

    fn ok(value: Value) -> (u16, Value) {
        (200, value)
    }

    #[allow(clippy::type_complexity)]
    fn core(answers: Vec<(u16, Value)>) -> (Arc<CoreState>, Arc<Mutex<Vec<String>>>) {
        let (url, log) = stub_log(answers);
        (Arc::new(core_for(&temp_dir("uploads"), &url)), log)
    }

    #[test]
    fn a_file_goes_to_romm_in_equal_pieces_and_is_scanned() {
        let (core, log) = core(vec![
            platforms(),
            ok(json!({"upload_id": "u1"})),
            ok(json!({})),
            ok(json!({})),
            ok(json!({})),
            ok(json!({"task_id": "t1"})),
        ]);
        let size = CHUNK + 2;
        let mut body = std::io::repeat(b'x').take(size);
        let answer = receive_rom(&core, "nes", "dir/Beta.nes", "", size, &mut body).unwrap();
        assert_eq!(answer["bytes"], json!(size));
        assert_eq!(answer["scan_task"], "t1");
        assert_eq!(answer["already_present"], false);
        let log = log.lock().unwrap();
        let sizes: Vec<usize> = log[2..4]
            .iter()
            .map(|line| line.matches('x').count())
            .collect();
        assert_eq!(sizes, [size as usize / 2; 2]);
        assert!(log[4].starts_with("POST /api/roms/upload/u1/complete"));
        assert!(log[5].contains("\"platforms\":[4]"), "{}", log[5]);
    }

    #[test]
    fn a_file_romm_has_is_scanned_not_sent() {
        let (core, log) = core(vec![platforms(), exists(), ok(json!({"task_id": "t1"}))]);
        let answer = check_from(&core, "NES", "Beta.nes", 10).unwrap();
        assert_eq!(
            (&answer["exists"], &answer["scan_task"]),
            (&json!(true), &json!("t1"))
        );
        assert_eq!(log.lock().unwrap().len(), 3);
        // A second file joins that scan, which then runs once more.
        let client = active_client(core.status.config()).unwrap();
        assert_eq!(scan(&core, &client, 4).0, "t1");
        assert!(core.uploads.scans.lock().unwrap()[&4].again);
    }

    #[test]
    fn an_upload_that_stops_early_is_cancelled() {
        let (core, log) = core(vec![
            platforms(),
            ok(json!({"upload_id": "u1"})),
            ok(json!({})),
        ]);
        let error = receive_rom(&core, "nes", "Beta.nes", "", 10, &mut &b"abc"[..]).unwrap_err();
        assert_eq!(error.status, 400);
        assert!(log.lock().unwrap()[2].starts_with("POST /api/roms/upload/u1/cancel"));
    }

    #[test]
    fn a_slow_assembly_that_finished_is_a_success() {
        let (core, _) = core(vec![
            platforms(),
            ok(json!({"upload_id": "u1"})),
            ok(json!({})),
            (504, json!({})),
            exists(),
            ok(json!({})),
        ]);
        let answer = receive_rom(&core, "nes", "Beta.nes", "", 3, &mut &b"abc"[..]).unwrap();
        assert_eq!(answer["already_present"], true);
    }
}
