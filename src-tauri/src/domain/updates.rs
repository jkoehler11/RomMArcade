//! GitHub release check, asset selection and install-kind rules, ported from
//! `rommarcade/updates.py`, plus the one install job at a time.  What an install
//! does to the files is in `update_install.rs`.

use std::fs;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, MutexGuard, PoisonError};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use regex::Regex;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};

use super::update_install;

pub const REPO: &str = "jkoehler11/RomMArcade";
pub const DEFAULT_API: &str = "https://api.github.com/repos/jkoehler11/RomMArcade/releases/latest";
pub const RELEASES_PAGE: &str = "https://github.com/jkoehler11/RomMArcade/releases";
pub const CHECK_TTL: f64 = 6.0 * 60.0 * 60.0;
pub const RETRY_TTL: f64 = 15.0 * 60.0;
pub const MAX_NOTES: usize = 1600;
pub const NOTES_MARKER: &str = "\n\u{2026} more in the release notes";
pub const BUILD_ASSET_NAME: &str = "BUILD";
pub const STAMP_LEN: usize = 7;

const ASSET_SUFFIX: [(&str, &str); 4] = [
    ("android", ".apk"),
    ("linux", ".appimage"),
    ("darwin", ".pkg"),
    ("win32", ".exe"),
];
const ASSET_WORDS: [(&str, &[&str]); 4] = [
    ("android", &["android"]),
    ("linux", &["linux"]),
    ("darwin", &["macos", "darwin", "osx"]),
    ("win32", &["windows", "win"]),
];

fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

fn now() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|duration| duration.as_secs_f64())
        .unwrap_or(0.0)
}

fn iso(stamp: f64) -> String {
    if stamp <= 0.0 {
        return String::new();
    }
    let seconds = stamp as i64;
    let days = seconds.div_euclid(86_400);
    let secs = seconds.rem_euclid(86_400);
    let (year, month, day) = civil_from_days(days);
    format!(
        "{:04}-{:02}-{:02}T{:02}:{:02}:{:02}Z",
        year,
        month,
        day,
        secs / 3600,
        (secs % 3600) / 60,
        secs % 60
    )
}

fn civil_from_days(days: i64) -> (i64, i64, i64) {
    let z = days + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = if m <= 2 { y + 1 } else { y };
    (year, m, d)
}

pub fn platform_key() -> &'static str {
    if cfg!(target_os = "windows") {
        "win32"
    } else if cfg!(target_os = "macos") {
        "darwin"
    } else if cfg!(target_os = "android") {
        "android"
    } else {
        "linux"
    }
}

/// `v0.2.10` sorts above `0.2.9`; a prerelease suffix compares as its numbers.
pub fn version_key(value: &str) -> Vec<u64> {
    let head = value
        .trim()
        .trim_start_matches(['v', 'V'])
        .split('-')
        .next()
        .unwrap_or("");
    let digits = Regex::new(r"\d+").unwrap();
    let parts: Vec<u64> = digits
        .find_iter(head)
        .take(4)
        .filter_map(|found| found.as_str().parse::<u64>().ok())
        .collect();
    if parts.is_empty() {
        vec![0]
    } else {
        parts
    }
}

pub fn is_newer(candidate: &str, current: &str) -> bool {
    version_key(candidate) > version_key(current)
}

/// The short form of a commit: a 40-char sha and its 7-char stamp are the same
/// build.
pub fn build_key(value: &str) -> String {
    value
        .trim()
        .to_lowercase()
        .chars()
        .take(STAMP_LEN)
        .collect()
}

/// The commit a release was built from, or "" when it names none.  The
/// `BUILD` asset wins over the sentence in the notes.
pub fn release_build(notes: &str, build_asset: &str) -> String {
    let asset = build_asset.trim().to_lowercase();
    let valid_asset = Regex::new(r"^[0-9a-f]{7,40}$").unwrap();
    if valid_asset.is_match(&asset) {
        return asset;
    }
    let sentence = Regex::new(r"(?i)built from commit\s+`?([0-9a-f]{7,40})`?").unwrap();
    sentence
        .captures(notes)
        .and_then(|caps| caps.get(1))
        .map(|found| found.as_str().to_lowercase())
        .unwrap_or_default()
}

pub fn compare_release(
    current: &str,
    current_build: &str,
    latest: &str,
    latest_build: &str,
) -> Value {
    let latest_version = latest.trim();
    let newer = !latest_version.is_empty() && is_newer(latest_version, current);
    let same_version =
        !latest_version.is_empty() && version_key(latest_version) == version_key(current);
    let mine = build_key(current_build);
    let theirs = build_key(latest_build);
    let rebuild = same_version && !mine.is_empty() && !theirs.is_empty() && mine != theirs;
    json!({
        "newer": newer,
        "same_version": same_version,
        "rebuild": rebuild,
        "available": newer || rebuild,
        "ahead": !latest_version.is_empty() && is_newer(current, latest_version),
    })
}

/// This machine's architecture from a `uname`-style string.
pub fn machine_arch(machine: Option<&str>) -> String {
    let value = match machine {
        Some(text) => text.trim().to_lowercase(),
        None => std::env::consts::ARCH.to_string(),
    };
    let value = value.as_str();
    if value.starts_with("aarch64") || value.starts_with("arm64") {
        "arm64".to_string()
    } else if value.starts_with("armv") || value.starts_with("armhf") || value.starts_with("armel")
    {
        "arm32".to_string()
    } else if value.starts_with("x86_64") || value.starts_with("amd64") || value.starts_with("x64")
    {
        "x86_64".to_string()
    } else if value.starts_with("i386") || value.starts_with("i686") || value.starts_with("x86") {
        "x86_32".to_string()
    } else {
        String::new()
    }
}

/// The architecture an asset name claims, or "" if it claims none.
pub fn asset_arch(name: &str) -> String {
    let low = name.to_lowercase();
    let patterns: [(&str, &str); 4] = [
        ("arm64", r"(?:^|[^a-z0-9])(aarch64|arm64)(?:[^a-z0-9]|$)"),
        (
            "arm32",
            r"(?:^|[^a-z0-9])(armv[5-8][a-z0-9]*|armhf|armel)(?:[^a-z0-9]|$)",
        ),
        (
            "x86_64",
            r"(?:^|[^a-z0-9])(x86_64|x64|amd64)(?:[^a-z0-9]|$)",
        ),
        ("x86_32", r"(?:^|[^a-z0-9])(i[36]86|x86)(?:[^a-z0-9]|$)"),
    ];
    for (family, pattern) in patterns {
        if Regex::new(pattern).unwrap().is_match(&low) {
            return family.to_string();
        }
    }
    String::new()
}

/// The one release asset this machine can install, or `None`.  A name claiming
/// another architecture is rejected rather than ranked below.
pub fn pick_asset(
    assets: &[Value],
    platform: Option<&str>,
    version: &str,
    machine: Option<&str>,
) -> Option<Value> {
    let key: &str = platform.unwrap_or(platform_key());
    let mine = machine_arch(machine);
    let mut allowed: Vec<String> = if mine.is_empty() {
        Vec::new()
    } else {
        vec![mine.clone()]
    };
    if key == "darwin" && mine == "arm64" {
        allowed.push("x86_64".to_string());
    }
    let mut filtered: Vec<&Value> = assets
        .iter()
        .filter(|asset| {
            let name = asset.get("name").and_then(Value::as_str).unwrap_or("");
            let arch = asset_arch(name);
            if mine.is_empty() {
                arch.is_empty()
            } else {
                arch.is_empty() || allowed.contains(&arch)
            }
        })
        .collect();
    let suffix = ASSET_SUFFIX
        .iter()
        .find(|(key_name, _)| *key_name == key)
        .map(|(_, suffix)| *suffix)
        .unwrap_or("");
    let words: &[&str] = ASSET_WORDS
        .iter()
        .find(|(key_name, _)| *key_name == key)
        .map(|(_, words)| *words)
        .unwrap_or(&[]);
    let mut matches: Vec<&Value> = filtered
        .drain(..)
        .filter(|asset| {
            let name = asset.get("name").and_then(Value::as_str).unwrap_or("");
            let low = name.to_lowercase();
            if !suffix.is_empty() && !low.ends_with(suffix) {
                return false;
            }
            // Releases up to 0.26.0 carried a debug APK.
            if key == "android" && low.contains("debug") {
                return false;
            }
            if !words.is_empty() && !words.iter().any(|word| low.contains(word)) {
                return false;
            }
            asset
                .get("browser_download_url")
                .is_some_and(|value| !value.is_null())
                || asset.get("url").is_some_and(|value| !value.is_null())
        })
        .collect();
    if !mine.is_empty() && matches.len() > 1 {
        let exact: Vec<&Value> = matches
            .iter()
            .copied()
            .filter(|asset| {
                asset
                    .get("name")
                    .and_then(Value::as_str)
                    .map(asset_arch)
                    .as_deref()
                    == Some(mine.as_str())
            })
            .collect();
        if !exact.is_empty() {
            matches = exact;
        }
    }
    if matches.len() > 1 && !version.is_empty() {
        let wanted = version.trim_start_matches(['v', 'V']);
        let named: Vec<&Value> = matches
            .iter()
            .copied()
            .filter(|asset| {
                asset
                    .get("name")
                    .and_then(Value::as_str)
                    .unwrap_or("")
                    .contains(wanted)
            })
            .collect();
        if !named.is_empty() {
            matches = named;
        }
    }
    matches.first().map(|asset| (*asset).clone())
}

/// Where an update would go and whether this copy may write there.
pub fn install_plan(kind: &str, target: &str, exe: &str) -> Value {
    let kind = if kind.trim().is_empty() {
        "source"
    } else {
        kind.trim()
    };
    if kind == "appimage" {
        let path = target;
        let looks = !path.is_empty()
            && path.to_lowercase().ends_with(".appimage")
            && Path::new(path).is_file();
        if !looks {
            return json!({
                "kind": kind,
                "target": path,
                "can_install": false,
                "note": "This copy does not run from an AppImage, so it has no file to replace.",
            });
        }
        if !folder_writable(Path::new(path)) {
            return json!({
                "kind": kind,
                "target": path,
                "can_install": false,
                "note": "The AppImage's folder is not writable; move it to somewhere you own.",
            });
        }
        return json!({
            "kind": kind,
            "target": path,
            "can_install": true,
            "note": "Replaces this AppImage and reopens RomMArcade.",
        });
    }
    if kind == "bundle" {
        let root = if target.is_empty() {
            Path::new(exe)
                .parent()
                .map(|parent| parent.to_string_lossy().to_string())
                .unwrap_or_default()
        } else {
            target.to_string()
        };
        let looks = Path::new(&root).is_dir()
            && Path::new(&root).join("_internal").is_dir()
            && Path::new(&root).join("RomMArcade").is_file();
        if !looks {
            return json!({
                "kind": kind,
                "target": root,
                "can_install": false,
                "note": "This copy does not look like an installed RomMArcade folder.",
            });
        }
        return json!({
            "kind": kind,
            "target": root,
            "can_install": true,
            "note": "Replaces this install folder and reopens RomMArcade.",
        });
    }
    if kind == "macos" {
        return json!({
            "kind": kind,
            "target": "",
            "can_install": true,
            "note": "Downloads the installer and opens it; finish there, then reopen RomMArcade.",
        });
    }
    if kind == "android" {
        return json!({
            "kind": kind,
            "target": "",
            "can_install": true,
            "note": "RomMArcade closes while Android installs the update. Open it again afterwards.",
        });
    }
    if kind == "windows" {
        return json!({
            "kind": kind,
            "target": "",
            "can_install": true,
            "note": "Runs the setup, which closes and reopens RomMArcade.",
        });
    }
    json!({
        "kind": "source",
        "target": "",
        "can_install": false,
        "note": "This copy runs from a source checkout. Update it with git pull, or install a release build.",
    })
}

fn truncate_notes(text: &str) -> String {
    let chars: Vec<char> = text.chars().collect();
    if chars.len() <= MAX_NOTES {
        return text.to_string();
    }
    let head: String = chars[..MAX_NOTES].iter().collect();
    let cut = head
        .rfind('\n')
        .map(|index| head[..index].to_string())
        .unwrap_or(head);
    let mut trimmed = cut.trim_end().to_string();
    if trimmed.ends_with('\u{2022}') {
        trimmed.pop();
        trimmed = trimmed.trim_end().to_string();
    }
    format!("{trimmed}{NOTES_MARKER}")
}

/// GitHub release markdown flattened to what a `<pre>` can show.
pub fn clean_notes(body: &str) -> String {
    let ident =
        Regex::new(r"(?i)^This release was built from commit\s+`?[0-9a-f]{7,40}`?\.?$").unwrap();
    let changelog = Regex::new(r"(?i)^\**Full Changelog\**: ").unwrap();
    let attribution = Regex::new(r"\s+by @[\w-]+(?:\[bot\])? in https?://\S+$").unwrap();
    let skip = Regex::new(r"^\s*(<!--|<img|!\[)").unwrap();
    let heading = Regex::new(r"^#+\s*").unwrap();
    let bullet = Regex::new(r"^[-*]\s+").unwrap();
    let link = Regex::new(r"\[([^\]]+)\]\([^)]+\)").unwrap();
    let mut lines: Vec<String> = Vec::new();
    for raw in body.replace("\r\n", "\n").split('\n') {
        let line = raw.trim_end();
        if line.trim().is_empty() {
            if lines.last().is_some_and(|last| !last.is_empty()) {
                lines.push(String::new());
            }
            continue;
        }
        if skip.is_match(line) {
            continue;
        }
        let mut flat = heading.replace(line, "").to_string();
        flat = bullet.replace(&flat, "\u{2022} ").to_string();
        flat = link.replace_all(&flat, "$1").to_string();
        flat = flat.replace("**", "").replace("__", "").replace('`', "");
        if ident.is_match(flat.trim()) || changelog.is_match(flat.trim()) {
            continue;
        }
        flat = attribution.replace(&flat, "").to_string();
        lines.push(flat.trim().to_string());
    }
    truncate_notes(lines.join("\n").trim())
}

pub fn sha256_hex(data: &[u8]) -> String {
    let mut hasher = Sha256::new();
    hasher.update(data);
    format!("{:x}", hasher.finalize())
}

/// Verify `sha256:<64 hex>` (GitHub's asset digest form) or a bare 64-char
/// hex against bytes on disk.  A mismatch removes the file so a corrupt or
/// truncated download never reaches the installer.
pub fn verify_file_sha256(path: &Path, expected: &str) -> Result<(), String> {
    let expected = expected.trim().trim_start_matches("sha256:").to_lowercase();
    if expected.is_empty() {
        return Ok(());
    }
    // Read in pieces: an emulator's APK can be larger than a TV's free memory.
    let mut hasher = Sha256::new();
    fs::File::open(path)
        .and_then(|mut file| std::io::copy(&mut file, &mut hasher))
        .map_err(|error| format!("could not read the download: {error}"))?;
    let actual = format!("{:x}", hasher.finalize());
    if actual != expected {
        let _ = fs::remove_file(path);
        return Err(format!(
            "The download did not match its published checksum (expected {expected}, got {actual})."
        ));
    }
    Ok(())
}

pub fn detect_kind(update_kind_env: &str, appimage_env: &str, frozen: bool) -> &'static str {
    if !update_kind_env.trim().is_empty() {
        // An explicit override keeps its own spelling.
        return match update_kind_env.trim() {
            "appimage" => "appimage",
            "bundle" => "bundle",
            "macos" => "macos",
            "windows" => "windows",
            "android" => "android",
            "source" => "source",
            _ => "source",
        };
    }
    if !appimage_env.trim().is_empty() {
        return "appimage";
    }
    if !frozen {
        return "source";
    }
    if cfg!(target_os = "macos") {
        "macos"
    } else if cfg!(target_os = "windows") {
        "windows"
    } else if cfg!(target_os = "android") {
        "android"
    } else {
        "bundle"
    }
}

fn empty_state() -> Value {
    json!({
        "checked_at": 0.0,
        "release": null,
        "error": "",
        "dismissed": "",
        "checked_version": "",
        "checked_build": "",
        "failed_at": 0.0,
        "failures": 0,
        "error_detail": "",
    })
}

/// Whether a file in this path's folder may be replaced.
fn folder_writable(path: &Path) -> bool {
    #[cfg(unix)]
    {
        use std::os::unix::ffi::OsStrExt;
        let folder = path.parent().unwrap_or(Path::new("."));
        std::ffi::CString::new(folder.as_os_str().as_bytes()).is_ok_and(|folder| {
            // SAFETY: a valid NUL-terminated string that outlives the call.
            unsafe { libc::access(folder.as_ptr(), libc::W_OK) == 0 }
        })
    }
    #[cfg(not(unix))]
    {
        let _ = path;
        true
    }
}

/// How long until the next try, as the card says it.
fn retry_text(seconds: f64) -> String {
    let minutes = (seconds / 60.0).round() as i64;
    let hours = (seconds / 3600.0).round() as i64;
    if seconds < 90.0 {
        "in less than two minutes".to_string()
    } else if minutes < 60 {
        format!("in about {minutes} minutes")
    } else if hours <= 1 {
        "in about 1 hour".to_string()
    } else {
        format!("in about {hours} hours")
    }
}

/// Cached GitHub release poll, same snapshot fields and install wording as the
/// Python `UpdateService`, plus one install job at a time.
pub struct UpdateService {
    api: String,
    current: String,
    build: String,
    kind: String,
    target: String,
    exe: String,
    state_path: PathBuf,
    lock: Mutex<Value>,
    download_dir: PathBuf,
    /// The running or last install, as the card shows it.
    job: Mutex<Value>,
    /// A Windows setup that did not land, found at this start.
    failed_update: Value,
}

impl UpdateService {
    pub fn new(
        api: Option<String>,
        current: &str,
        build: &str,
        kind: &str,
        target: &str,
        exe: &str,
        state_path: PathBuf,
    ) -> Self {
        let mut state = empty_state();
        if let Ok(text) = fs::read_to_string(&state_path) {
            if let Ok(Value::Object(stored)) = serde_json::from_str::<Value>(&text) {
                if let Some(map) = state.as_object_mut() {
                    for (key, value) in stored {
                        map.insert(key, value);
                    }
                }
            }
        }
        let api = api
            .filter(|value| !value.trim().is_empty())
            .or_else(|| {
                std::env::var("ROMMARCADE_UPDATE_API")
                    .ok()
                    .filter(|value| !value.trim().is_empty())
            })
            .unwrap_or_else(|| DEFAULT_API.to_string());
        let download_dir = state_path.with_file_name("updates");
        update_install::prune_setups(&download_dir, None);
        UpdateService {
            download_dir,
            job: Mutex::new(Value::Null),
            failed_update: update_install::take_failed_update(&std::env::temp_dir(), current),
            api,
            current: current.to_string(),
            build: build.to_string(),
            kind: kind.to_string(),
            target: target.to_string(),
            exe: exe.to_string(),
            state_path,
            lock: Mutex::new(state),
        }
    }

    fn save(&self, state: &Value) {
        if let Some(parent) = self.state_path.parent() {
            let _ = fs::create_dir_all(parent);
        }
        let temp = self.state_path.with_extension("json.tmp");
        if let Ok(text) = serde_json::to_string_pretty(state) {
            if fs::write(&temp, format!("{text}\n")).is_ok() {
                let _ = fs::rename(&temp, &self.state_path);
            }
        }
    }

    fn answer_matches(&self, state: &Value) -> bool {
        state
            .get("checked_version")
            .and_then(Value::as_str)
            .unwrap_or("")
            == self.current
            && state
                .get("checked_build")
                .and_then(Value::as_str)
                .unwrap_or("")
                == self.build
    }

    fn retry_wait(&self, state: &Value) -> f64 {
        let base = std::env::var("ROMMARCADE_UPDATE_RETRY_DELAY")
            .ok()
            .and_then(|value| value.trim().parse::<f64>().ok())
            .unwrap_or(RETRY_TTL);
        let failures = state
            .get("failures")
            .and_then(Value::as_u64)
            .unwrap_or(0)
            .max(1);
        (base * 2f64.powi(failures as i32 - 1)).min(CHECK_TTL)
    }

    pub fn snapshot(&self) -> Value {
        let state = self
            .lock
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
            .clone();
        let matches = self.answer_matches(&state);
        let mut release = if matches {
            state.get("release").cloned().unwrap_or(Value::Null)
        } else {
            Value::Null
        };
        if release.is_null() {
            release = json!({});
        }
        let checked_at = if matches {
            state
                .get("checked_at")
                .and_then(Value::as_f64)
                .unwrap_or(0.0)
        } else {
            0.0
        };
        let error = if matches {
            state
                .get("error")
                .and_then(Value::as_str)
                .unwrap_or("")
                .to_string()
        } else {
            String::new()
        };
        let error_detail = if matches {
            state
                .get("error_detail")
                .and_then(Value::as_str)
                .unwrap_or("")
                .to_string()
        } else {
            String::new()
        };
        let latest = release
            .get("version")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string();
        let latest_build = release
            .get("build")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string();
        let plan = install_plan(&self.kind, &self.target, &self.exe);
        let state_cmp = compare_release(&self.current, &self.build, &latest, &latest_build);
        let available = state_cmp["available"].as_bool().unwrap_or(false);
        let rebuild = state_cmp["rebuild"].as_bool().unwrap_or(false);
        let ahead = state_cmp["ahead"].as_bool().unwrap_or(false);
        let asset = release
            .get("asset")
            .filter(|value| !value.is_null())
            .cloned();
        let can_install =
            plan["can_install"].as_bool().unwrap_or(false) && available && asset.is_some();
        let mut note = plan["note"].as_str().unwrap_or("").to_string();
        let mut state_note = String::new();
        if available && asset.is_none() {
            let name = release.get("name").and_then(Value::as_str).unwrap_or("");
            let shown = if name.is_empty() {
                latest.as_str()
            } else {
                name
            };
            state_note = format!("The {shown} release has no build for this platform.");
            note.clear();
        } else if rebuild {
            state_note = format!("The {latest} release was built again after this copy.");
        }
        let dismissed = state
            .get("dismissed")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string();
        let url = release
            .get("url")
            .and_then(Value::as_str)
            .filter(|value| !value.is_empty())
            .unwrap_or(RELEASES_PAGE);
        let asset_out = asset.as_ref().map(|chosen| {
            json!({
                "name": chosen.get("name").cloned().unwrap_or(Value::Null),
                "size": chosen.get("size").cloned().unwrap_or(json!(0)),
                "url": chosen.get("url").cloned().unwrap_or(json!("")),
            })
        });
        json!({
            "current": self.current,
            "current_build": self.build,
            "build": latest_build,
            "latest": latest,
            "available": available,
            "rebuild": rebuild,
            "ahead": ahead,
            "dismissed": !latest.is_empty() && dismissed == latest,
            "checked_at": iso(checked_at),
            "error": error,
            "error_detail": error_detail,
            "url": url,
            "published_at": release.get("published_at").cloned().unwrap_or(json!("")),
            "notes": release.get("notes").cloned().unwrap_or(json!("")),
            "asset": asset_out,
            "install_kind": plan["kind"],
            "can_install": can_install,
            "install_note": note,
            "state_note": state_note,
            "job": lock(&self.job).clone(),
            "failed_update": self.failed_update,
        })
    }

    pub fn dismiss(&self, version: &str) -> Value {
        {
            let mut state = self
                .lock
                .lock()
                .unwrap_or_else(|poisoned| poisoned.into_inner());
            state["dismissed"] = json!(version);
            let copy = state.clone();
            self.save(&copy);
        }
        self.snapshot()
    }

    fn remember(&self, error: &str, detail: &str) {
        let mut state = self
            .lock
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        // A saved answer about another build says nothing about this one; an
        // answer about this build is still the last good one.
        if !self.answer_matches(&state) {
            state["release"] = Value::Null;
            state["checked_at"] = json!(0.0);
            state["checked_version"] = json!(self.current);
            state["checked_build"] = json!(self.build);
        }
        let failures = state.get("failures").and_then(Value::as_u64).unwrap_or(0) + 1;
        state["error_detail"] = json!(detail);
        state["failed_at"] = json!(now());
        state["failures"] = json!(failures);
        let retry = retry_text(self.retry_wait(&state));
        state["error"] = json!(format!("{error} It tries again {retry}."));
        println!("rommarcade: update check failed (attempt {failures}, next {retry}): {detail}");
        let copy = state.clone();
        self.save(&copy);
    }

    /// Fetch the latest release unless the cached answer is still fresh (and
    /// asked by this exact build), or a failed attempt is still cooling down.
    pub fn check(&self, force: bool) -> Value {
        let (answered, failed_at, retry_wait) = {
            let state = self
                .lock
                .lock()
                .unwrap_or_else(|poisoned| poisoned.into_inner());
            let answered = state.get("release").is_some_and(|value| !value.is_null())
                && self.answer_matches(&state)
                && now()
                    - state
                        .get("checked_at")
                        .and_then(Value::as_f64)
                        .unwrap_or(0.0)
                    < CHECK_TTL;
            let failed_at = state
                .get("failed_at")
                .and_then(Value::as_f64)
                .unwrap_or(0.0);
            (answered, failed_at, self.retry_wait(&state))
        };
        if !force {
            if answered {
                return self.snapshot();
            }
            if failed_at > 0.0 && now() - failed_at < retry_wait {
                return self.snapshot();
            }
        }
        let client = match super::tls::roots(reqwest::blocking::Client::builder())
            .timeout(std::time::Duration::from_secs(20))
            .user_agent(crate::domain::romm::USER_AGENT)
            .build()
        {
            Ok(client) => client,
            Err(error) => {
                self.remember("GitHub couldn't be reached.", &error.to_string());
                return self.snapshot();
            }
        };
        let response = match client
            .get(&self.api)
            .header("Accept", "application/vnd.github+json")
            .header("X-GitHub-Api-Version", "2022-11-28")
            .send()
        {
            Ok(response) => response,
            Err(error) => {
                self.remember("GitHub couldn't be reached.", &error.to_string());
                return self.snapshot();
            }
        };
        let status = response.status();
        if !status.is_success() {
            let code = status.as_u16();
            let message = if code == 404 {
                "GitHub says RomMArcade has no published releases.".to_string()
            } else if code == 403 || code == 429 {
                "GitHub is limiting how often RomMArcade can check for releases.".to_string()
            } else {
                format!("GitHub answered the update check with an error (HTTP {code}).")
            };
            self.remember(&message, &format!("HTTP {}", status.as_u16()));
            return self.snapshot();
        }
        let payload: Value = match response.json() {
            Ok(payload) => payload,
            Err(error) => {
                self.remember(
                    "GitHub answered, but not with a release RomMArcade could read.",
                    &error.to_string(),
                );
                return self.snapshot();
            }
        };
        let tag = payload
            .get("tag_name")
            .and_then(Value::as_str)
            .unwrap_or("");
        if tag.is_empty() {
            self.remember(
                "GitHub answered, but not with a release RomMArcade could read.",
                "",
            );
            return self.snapshot();
        }
        let version = tag.trim().trim_start_matches(['v', 'V']).to_string();
        let assets: Vec<Value> = payload
            .get("assets")
            .and_then(Value::as_array)
            .cloned()
            .unwrap_or_default();
        let chosen = pick_asset(&assets, None, &version, None);
        let body = payload.get("body").and_then(Value::as_str).unwrap_or("");
        let build_asset = Self::published_build(&client, &assets);
        let build = release_build(body, &build_asset);
        let name = payload
            .get("name")
            .and_then(Value::as_str)
            .filter(|value| !value.is_empty())
            .unwrap_or(tag);
        let html_url = payload
            .get("html_url")
            .and_then(Value::as_str)
            .filter(|value| !value.is_empty())
            .unwrap_or(RELEASES_PAGE);
        let mut release = json!({
            "version": version,
            "build": build,
            "tag": tag,
            "name": name,
            "notes": clean_notes(body),
            "url": html_url,
            "published_at": payload.get("published_at").and_then(Value::as_str).unwrap_or(""),
            "asset": Value::Null,
        });
        if let Some(chosen) = chosen {
            let url = chosen
                .get("browser_download_url")
                .or_else(|| chosen.get("url"))
                .cloned()
                .unwrap_or(Value::Null);
            release["asset"] = json!({
                "name": chosen.get("name").cloned().unwrap_or(Value::Null),
                "size": chosen.get("size").cloned().unwrap_or(json!(0)),
                "url": url,
                "digest": chosen.get("digest").and_then(Value::as_str).unwrap_or(""),
            });
        }
        {
            let mut state = self
                .lock
                .lock()
                .unwrap_or_else(|poisoned| poisoned.into_inner());
            *state = json!({
                "checked_at": now(),
                "checked_version": self.current,
                "checked_build": self.build,
                "release": release,
                "error": "",
                "error_detail": "",
                "failed_at": 0.0,
                "failures": 0,
                "dismissed": state.get("dismissed").cloned().unwrap_or(json!("")),
            });
            let copy = state.clone();
            self.save(&copy);
        }
        self.snapshot()
    }

    /// Check shortly after the start, then once in a while.
    pub fn watch(self: &Arc<Self>) {
        let service = self.clone();
        let delay = std::env::var("ROMMARCADE_UPDATE_DELAY")
            .ok()
            .and_then(|value| value.trim().parse().ok())
            .unwrap_or(12);
        let spawned = std::thread::Builder::new()
            .name("updates".to_string())
            .spawn(move || {
                std::thread::sleep(Duration::from_secs(delay));
                loop {
                    service.check(false);
                    std::thread::sleep(Duration::from_secs(1800));
                }
            });
        if let Err(error) = spawned {
            println!("rommarcade: no background update check: {error}");
        }
    }

    /// Download and install the release the card offers.  `exit` closes this
    /// process once the new copy is ready to take over.
    pub fn install(
        self: &Arc<Self>,
        busy: bool,
        exit: impl FnOnce() + Send + 'static,
    ) -> Result<Value, String> {
        let snapshot = self.snapshot();
        let text = |key: &str| snapshot[key].as_str().unwrap_or("").to_string();
        if snapshot["available"] != json!(true) {
            return Err("This copy is already on the latest release.".into());
        }
        if snapshot["asset"].is_null() {
            return Err(text("state_note"));
        }
        if snapshot["can_install"] != json!(true) {
            return Err(text("install_note"));
        }
        if busy {
            return Err(
                "A game download is still running. Finish or cancel it, then install the update."
                    .into(),
            );
        }
        // The stored row: the card's copy has no checksum.
        let asset = lock(&self.lock)["release"]["asset"].clone();
        let version = text("latest");
        {
            let mut job = lock(&self.job);
            if matches!(
                job["status"].as_str(),
                Some("downloading" | "installing" | "restarting")
            ) {
                return Err("An update is already running.".into());
            }
            *job = json!({
                "status": "downloading",
                "version": version,
                "progress": 0.0,
                "received": 0,
                "total": asset["size"],
                "message": format!("Downloading {}", asset["name"].as_str().unwrap_or("the update")),
                "error": "",
                "started_at": now(),
                "finished_at": 0.0,
                // macOS finishes in its own installer; the others come back.
                "restart_required": matches!(self.kind.as_str(), "macos" | "android"),
            });
        }
        let service = self.clone();
        std::thread::spawn(move || match service.run(&asset, &version) {
            Ok((status, message)) => {
                println!("rommarcade: update to {version}: {message}");
                service.job_update(json!({
                    "status": status, "message": message, "finished_at": now(),
                }));
                if status == "restarting" {
                    // Long enough for the page to show the sentence.
                    std::thread::sleep(Duration::from_millis(2500));
                    exit();
                }
            }
            Err(message) => {
                println!("rommarcade: update to {version} failed: {message}");
                service.job_update(json!({
                    "status": "error", "error": message, "message": message, "finished_at": now(),
                }));
            }
        });
        Ok(self.snapshot())
    }

    fn job_update(&self, fields: Value) {
        let mut job = lock(&self.job);
        for (key, value) in fields.as_object().into_iter().flatten() {
            job[key] = value.clone();
        }
    }

    /// The install itself: the job's last status and its sentence.
    fn run(&self, asset: &Value, version: &str) -> Result<(&'static str, String), String> {
        // Asked before the download, which would otherwise be for nothing.
        if self.kind == "android" {
            update_install::android_may_install()?;
        }
        let file = update_install::download(asset, &self.download_dir, |received, total| {
            let progress = (received as f64 / total.max(1) as f64).min(0.99);
            self.job_update(json!({"received": received, "total": total, "progress": progress}));
        })?;
        self.job_update(json!({
            "status": "installing", "progress": 1.0, "message": format!("Installing {version}"),
        }));
        match self.kind.as_str() {
            "appimage" => {
                let target = Path::new(&self.target);
                let result = update_install::install_appimage(target, &file, &self.current);
                let _ = fs::remove_file(&file);
                result?;
                update_install::relaunch_after_exit(target)?;
                Ok(("restarting", "RomMArcade is restarting\u{2026}".into()))
            }
            "windows" => {
                update_install::prune_setups(&self.download_dir, Some(&file));
                update_install::install_windows(&file, &self.current, version)?;
                Ok(("restarting", format!("Updating to {version}. The window closes while Setup installs it, and RomMArcade reopens by itself when Setup finishes.")))
            }
            "android" => {
                // Android closes this process to replace it, so an answer
                // means it did not.
                let result = update_install::install_android(&file, "");
                let _ = fs::remove_file(&file);
                result?;
                Ok((
                    "done",
                    "The update is installed. Close RomMArcade and open it again.".into(),
                ))
            }
            "macos" => {
                update_install::install_macos(&file)?;
                Ok((
                    "done",
                    "The installer is open. Finish it there, then reopen RomMArcade.".into(),
                ))
            }
            _ => Err("This copy cannot update itself.".into()),
        }
    }

    fn published_build(client: &reqwest::blocking::Client, assets: &[Value]) -> String {
        let entry = assets.iter().find(|asset| {
            asset
                .get("name")
                .and_then(Value::as_str)
                .map(|name| name.trim().eq_ignore_ascii_case(BUILD_ASSET_NAME))
                .unwrap_or(false)
        });
        let Some(entry) = entry else {
            return String::new();
        };
        let url = entry
            .get("browser_download_url")
            .or_else(|| entry.get("url"))
            .and_then(Value::as_str)
            .filter(|value| !value.is_empty());
        let Some(url) = url else {
            return String::new();
        };
        let Ok(response) = client.get(url).header("Accept", "text/plain").send() else {
            return String::new();
        };
        if !response.status().is_success() {
            return String::new();
        }
        response
            .text()
            .map(|text| text.chars().take(64).collect::<String>())
            .unwrap_or_default()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{Read, Write};
    use std::net::TcpListener;
    use std::thread;

    fn temp_dir(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "rommarcade-updates-test-{name}-{}-{}",
            std::process::id(),
            uuid::Uuid::new_v4().simple()
        ));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn version_and_build_comparison_matches_the_python_rules() {
        assert!(is_newer("0.2.10", "0.2.9"));
        assert!(is_newer("v0.22.0", "0.21.20"));
        assert!(!is_newer("0.21.20", "0.21.20"));
        assert_eq!(build_key("ABCDEF1234567890"), "abcdef1");
        let same = compare_release("0.21.20", "261342c", "0.21.20", "261342c123456");
        assert_eq!(same["available"], json!(false));
        let rebuilt = compare_release("0.21.20", "aaaaaaa", "0.21.20", "bbbbbbb");
        assert_eq!(rebuilt["rebuild"], json!(true));
        assert_eq!(rebuilt["available"], json!(true));
        let newer = compare_release("0.21.20", "", "0.22.0", "");
        assert_eq!(newer["newer"], json!(true));
        assert_eq!(newer["available"], json!(true));
        let ahead = compare_release("0.23.0", "", "0.22.0", "");
        assert_eq!(ahead["newer"], json!(false));
        assert_eq!(ahead["available"], json!(false));
        assert_eq!(ahead["ahead"], json!(true));
    }

    #[test]
    fn asset_selection_rejects_other_architectures_and_platforms() {
        let assets = vec![
            json!({"name": "RomMArcade-ubuntu-aarch64.AppImage", "browser_download_url": "https://x/a"}),
            json!({"name": "RomMArcade-linux-x86_64.AppImage", "browser_download_url": "https://x/b"}),
            json!({"name": "RomMArcade-windows-x64-setup.exe", "browser_download_url": "https://x/c"}),
            json!({"name": "RomMArcade-0.26.0-android-debug.apk", "browser_download_url": "https://x/d"}),
            json!({"name": "RomMArcade-0.27.0-android.apk", "browser_download_url": "https://x/e"}),
        ];
        let phone = pick_asset(&assets, Some("android"), "0.27.0", Some("aarch64")).unwrap();
        assert_eq!(phone["name"], json!("RomMArcade-0.27.0-android.apk"));
        assert!(pick_asset(&assets[..4], Some("android"), "0.26.0", Some("aarch64")).is_none());
        let chosen = pick_asset(&assets, Some("linux"), "0.21.21", Some("x86_64")).unwrap();
        assert_eq!(chosen["name"], json!("RomMArcade-linux-x86_64.AppImage"));
        let none = pick_asset(&assets, Some("linux"), "0.21.21", Some("riscv64"));
        assert!(none.is_none());
        assert_eq!(asset_arch("RomMArcade-linux-arm64.AppImage"), "arm64");
        assert_eq!(asset_arch("RomMArcade-windows-x64-setup.exe"), "x86_64");
        assert_eq!(asset_arch("RomMArcade-linux-x86.AppImage"), "x86_32");
    }

    #[test]
    fn notes_are_flattened_and_truncated_with_the_marker() {
        let body = "## Highlights\n\n- Added **thing** by @someone in https://github.com/x/y/pull/1\n- See [docs](https://example.com)\n\nThis release was built from commit `abc1234`.\n\n**Full Changelog**: https://github.com/x/y/compare/a...b\n";
        let notes = clean_notes(body);
        assert_eq!(
            notes,
            "Highlights\n\n\u{2022} Added thing\n\u{2022} See docs"
        );
        let long = "line of text\n".repeat(300);
        let cut = clean_notes(&long);
        assert!(cut.ends_with(NOTES_MARKER));
        assert!(cut.chars().count() <= MAX_NOTES + NOTES_MARKER.chars().count());
    }

    #[test]
    fn sha256_verification_removes_a_mismatched_download() {
        let dir = temp_dir("digest");
        let path = dir.join("RomMArcade.AppImage");
        fs::write(&path, b"payload").unwrap();
        let good = format!("sha256:{}", sha256_hex(b"payload"));
        assert!(verify_file_sha256(&path, &good).is_ok());
        assert!(path.exists());
        let bad = format!("sha256:{}", "0".repeat(64));
        assert!(verify_file_sha256(&path, &bad).is_err());
        assert!(!path.exists());
    }

    #[test]
    fn install_plan_reports_kind_and_can_install() {
        let dir = temp_dir("plan");
        let source = install_plan("source", "", "/usr/bin/python3");
        assert_eq!(source["can_install"], json!(false));
        assert_eq!(source["kind"], json!("source"));
        let missing = install_plan("appimage", &dir.join("nope.AppImage").to_string_lossy(), "");
        assert_eq!(missing["can_install"], json!(false));
        let appimage = dir.join("RomMArcade.AppImage");
        fs::write(&appimage, b"x").unwrap();
        let ok = install_plan("appimage", &appimage.to_string_lossy(), "");
        assert_eq!(ok["can_install"], json!(true));
        let windows = install_plan("windows", "", "");
        assert_eq!(windows["can_install"], json!(true));
        assert!(windows["note"].as_str().unwrap().contains("setup"));
    }

    #[test]
    fn snapshot_reports_the_same_states_as_python() {
        let dir = temp_dir("snapshot");
        let state = dir.join("update-state.json");
        let service = UpdateService::new(
            Some("http://127.0.0.1:1/never".to_string()),
            "0.21.20",
            "",
            "source",
            "",
            "",
            state.clone(),
        );
        let initial = service.snapshot();
        assert_eq!(initial["available"], json!(false));
        assert_eq!(initial["can_install"], json!(false));
        assert_eq!(initial["notes"], json!(""));
        assert_eq!(initial["dismissed"], json!(false));
        // Seed an answer from this build: rebuild state shows the state note.
        {
            let mut locked = service.lock.lock().unwrap();
            locked["checked_version"] = json!("0.21.20");
            locked["checked_build"] = json!("");
            locked["checked_at"] = json!(now());
            locked["release"] = json!({
                "version": "0.21.20",
                "build": "bbbbbbb",
                "name": "RomMArcade 0.21.20",
                "notes": "Notes",
                "url": "https://github.com/jkoehler11/RomMArcade/releases/tag/v0.21.20",
                "asset": {"name": "RomMArcade-linux-x86_64.AppImage", "size": 10, "url": "https://x/a", "digest": ""},
            });
        }
        let rebuild = service.snapshot();
        assert_eq!(rebuild["available"], json!(false));
        assert_eq!(rebuild["current"], json!("0.21.20"));
        let dismissed = service.dismiss("0.21.20");
        assert_eq!(dismissed["dismissed"], json!(true));
    }

    #[test]
    fn check_reads_the_github_release_and_caches_it() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let hits = std::sync::Arc::new(std::sync::atomic::AtomicUsize::new(0));
        let counter = hits.clone();
        let body = json!({
            "tag_name": "v0.22.0",
            "name": "RomMArcade 0.22.0",
            "body": "## New\n- **Big** thing\n\nThis release was built from commit `abcdef1234`.",
            "html_url": "https://github.com/jkoehler11/RomMArcade/releases/tag/v0.22.0",
            "published_at": "2026-12-01T00:00:00Z",
            "assets": [
                {"name": "RomMArcade-linux-x86_64.AppImage", "size": 123, "browser_download_url": "https://x/app.AppImage", "digest": "sha256:abc"},
                {"name": "RomMArcade-linux-aarch64.AppImage", "size": 123, "browser_download_url": "https://x/arm.AppImage", "digest": "sha256:abc"},
                {"name": "RomMArcade-0.22.0-windows-x64-setup.exe", "size": 456, "browser_download_url": "https://x/setup.exe", "digest": "sha256:def"},
                {"name": "RomMArcade-0.22.0-macos-universal.pkg", "size": 789, "browser_download_url": "https://x/mac.pkg", "digest": "sha256:123"},
                {"name": "BUILD", "size": 8, "browser_download_url": format!("http://127.0.0.1:{port}/build")}
            ]
        })
        .to_string();
        thread::spawn(move || {
            for stream in listener.incoming() {
                let Ok(mut stream) = stream else { continue };
                let mut buffer = [0u8; 4096];
                let _ = stream.read(&mut buffer);
                counter.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
                let (status_line, payload) = {
                    let text = String::from_utf8_lossy(&buffer);
                    if text.starts_with("GET /build") {
                        ("HTTP/1.1 200 OK", "abcdef1234".to_string())
                    } else {
                        ("HTTP/1.1 200 OK", body.clone())
                    }
                };
                let response = format!(
                    "{status_line}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{payload}",
                    payload.len()
                );
                let _ = stream.write_all(response.as_bytes());
            }
        });
        let dir = temp_dir("check");
        let service = UpdateService::new(
            Some(format!("http://127.0.0.1:{port}/latest")),
            "0.21.20",
            "",
            "source",
            "",
            "",
            dir.join("update-state.json"),
        );
        let first = service.check(true);
        assert_eq!(first["latest"], json!("0.22.0"));
        assert_eq!(first["build"], json!("abcdef1234"));
        assert_eq!(first["available"], json!(true));
        assert_eq!(first["can_install"], json!(false));
        assert_eq!(first["install_kind"], json!("source"));
        assert_eq!(first["notes"], json!("New\n\u{2022} Big thing"));
        let expected_asset = if cfg!(target_os = "windows") {
            "RomMArcade-0.22.0-windows-x64-setup.exe"
        } else if cfg!(target_os = "macos") {
            "RomMArcade-0.22.0-macos-universal.pkg"
        } else if cfg!(target_arch = "aarch64") {
            "RomMArcade-linux-aarch64.AppImage"
        } else {
            "RomMArcade-linux-x86_64.AppImage"
        };
        assert_eq!(first["asset"]["name"], json!(expected_asset));
        let before = hits.load(std::sync::atomic::Ordering::SeqCst);
        let cached = service.check(false);
        assert_eq!(cached["latest"], json!("0.22.0"));
        assert_eq!(
            hits.load(std::sync::atomic::Ordering::SeqCst),
            before,
            "a fresh answer from this build must not ask GitHub again"
        );
        assert!(dir.join("update-state.json").exists());
    }

    #[test]
    fn a_failed_check_keeps_the_last_answer_and_says_when_it_retries() {
        let dir = temp_dir("failed-check");
        let service = UpdateService::new(
            Some("http://127.0.0.1:1/latest".into()),
            "1.0",
            "",
            "source",
            "",
            "",
            dir.join("update-state.json"),
        );
        let first = service.check(true);
        assert_eq!(
            first["error"],
            "GitHub couldn't be reached. It tries again in about 15 minutes."
        );
        assert_eq!(first["checked_at"], "");
        {
            let mut state = lock(&service.lock);
            state["release"] = json!({"version": "1.1"});
            state["checked_at"] = json!(now());
        }
        let second = service.check(true);
        assert_eq!(second["latest"], "1.1");
        assert!(second["error"]
            .as_str()
            .unwrap()
            .ends_with("in about 30 minutes."));
        lock(&service.lock)["checked_version"] = json!("0.9");
        assert_eq!(service.check(true)["latest"], "");
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn an_install_refuses_verifies_and_replaces() {
        let script = b"#!/bin/sh\necho RomMArcade 2.0\n";
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("http://{}/app", listener.local_addr().unwrap());
        thread::spawn(move || {
            for mut stream in listener.incoming().flatten() {
                let _ = stream.read(&mut [0u8; 4096]);
                let head = format!(
                    "HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                    script.len()
                );
                let _ = stream.write_all(&[head.as_bytes(), script].concat());
            }
        });
        let dir = temp_dir("install");
        let target = dir.join("RomMArcade.AppImage");
        fs::write(&target, "old").unwrap();
        let service = Arc::new(UpdateService::new(
            None,
            "1.0",
            "",
            "appimage",
            &target.to_string_lossy(),
            "",
            dir.join("update-state.json"),
        ));
        let offer = |digest: &str| {
            let mut state = lock(&service.lock);
            state["checked_version"] = json!("1.0");
            state["checked_at"] = json!(now());
            state["release"] = json!({"version": "2.0", "asset": {
                "name": "RomMArcade-2.0-linux-x86_64.AppImage", "size": script.len(),
                "url": url, "digest": format!("sha256:{digest}"),
            }});
        };
        let finished = || loop {
            let job = service.snapshot()["job"].clone();
            if job["finished_at"] != json!(0.0) {
                return job;
            }
            thread::sleep(Duration::from_millis(20));
        };
        assert!(service
            .install(false, || ())
            .unwrap_err()
            .contains("already on"));
        offer(&"0".repeat(64));
        assert!(service
            .install(true, || ())
            .unwrap_err()
            .contains("still running"));
        service
            .install(false, || panic!("nothing was installed"))
            .unwrap();
        let job = finished();
        assert_eq!(job["status"], "error");
        assert!(job["error"].as_str().unwrap().contains("checksum"), "{job}");
        assert_eq!(fs::read_to_string(&target).unwrap(), "old");

        offer(&sha256_hex(script));
        // Not run to its end: that would start the script when the test exits.
        let file = update_install::download(
            &lock(&service.lock)["release"]["asset"].clone(),
            &service.download_dir,
            |_, _| (),
        )
        .unwrap();
        update_install::install_appimage(&target, &file, "1.0").unwrap();
        assert_eq!(fs::read(&target).unwrap(), script);
        assert!(!service
            .download_dir
            .join("RomMArcade-2.0-linux-x86_64.AppImage.part")
            .exists());
    }
}
