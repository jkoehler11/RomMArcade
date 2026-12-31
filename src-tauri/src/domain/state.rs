//! Local installs, play history and play time (`state.json`), ported from
//! `rommarcade/state.py`.
//!
//! Same file, same keys and the same atomic write.  Like the config store this
//! is stateless per call: the file on disk is the truth, so Python and Rust can
//! share one data directory while Python still serves emulation routes.
//!
//! RomM numbers its games per server, so each server has a file of its own
//! (#679).  The one that was there first keeps `state.json` in the data
//! folder, and the file says whose it is; every other server's is in
//! `servers/<id>/`.

use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

use serde_json::{json, Map, Value};

use crate::domain::config::{comparable_url, format_utc_iso, truthy};
use crate::domain::paths;

pub const MIN_PLAYTIME_SESSION: i64 = 10;
pub const MAX_PLAYTIME_SESSIONS: usize = 500;

fn now_seconds() -> i64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|duration| duration.as_secs() as i64)
        .unwrap_or(0)
}

/// Python `time.strftime("%Y-%m-%dT%H:%M:%S%z")` in UTC (`+0000` suffix).
pub(crate) fn now_stamp() -> String {
    format_utc_iso(now_seconds()).replace("+00:00", "+0000")
}

fn as_int(value: &Value) -> Option<i64> {
    match value {
        Value::Number(number) => number
            .as_i64()
            .or_else(|| number.as_f64().map(|f| f as i64)),
        Value::String(text) => text.trim().parse::<i64>().ok(),
        Value::Bool(true) => Some(1),
        Value::Bool(false) => Some(0),
        _ => None,
    }
}

fn clean_sessions(values: &Value) -> Vec<(i64, i64)> {
    let mut out: Vec<(i64, i64)> = Vec::new();
    if let Value::Array(items) = values {
        for item in items {
            let Some(pair) = item.as_array() else {
                continue;
            };
            if pair.len() != 2 {
                continue;
            }
            let (Some(started), Some(secs)) = (as_int(&pair[0]), as_int(&pair[1])) else {
                continue;
            };
            if started <= 0 || secs <= 0 {
                continue;
            }
            out.push((started, secs));
        }
    }
    out.sort();
    let len = out.len();
    if len > MAX_PLAYTIME_SESSIONS {
        out.drain(0..len - MAX_PLAYTIME_SESSIONS);
    }
    out
}

type Folder = Box<dyn Fn() -> Option<PathBuf> + Send + Sync>;

type AskServers = Box<dyn Fn() -> Servers + Send + Sync>;

/// The saved RomM servers, by id and address.
#[derive(Clone, Default)]
pub struct Servers {
    pub active: (String, String),
    pub ids: Vec<String>,
}

/// Where the games and the plays of whoever is here now are kept.  Work that
/// ends later writes there, whatever server is in use by then.
#[derive(Clone, Debug, PartialEq)]
pub struct Files {
    installs: PathBuf,
    played: PathBuf,
    server: String,
}

/// The folder name a server's or an account's files go under.
pub fn folder_name(server_id: &str) -> String {
    server_id
        .chars()
        .filter(|ch| ch.is_ascii_alphanumeric() || matches!(ch, '-' | '_'))
        .collect()
}

fn is_live(entry: &Value) -> bool {
    let path = entry.get("path").and_then(Value::as_str).unwrap_or("");
    Path::new(path).exists()
}

pub struct StateStore {
    path: PathBuf,
    servers: Option<AskServers>,
    /// Where the player's own history is kept, when it is not in `path`.
    own: Option<Folder>,
    lock: Mutex<()>,
}

impl StateStore {
    pub fn new(path: Option<PathBuf>) -> Self {
        StateStore {
            path: path.unwrap_or_else(paths::state_path),
            servers: None,
            own: None,
            lock: Mutex::new(()),
        }
    }

    /// Keep history and play time in the folder this names, while it names one.
    /// The games on this machine are everyone's.
    pub fn with_own(
        mut self,
        folder: impl Fn() -> Option<PathBuf> + Send + Sync + 'static,
    ) -> Self {
        self.own = Some(Box::new(folder));
        self
    }

    /// Keep each server's games and plays apart.
    pub fn with_servers(mut self, ask: impl Fn() -> Servers + Send + Sync + 'static) -> Self {
        self.servers = Some(Box::new(ask));
        self
    }

    /// The server in use; empty when there is none, or only ever one.
    pub fn server(&self) -> String {
        self.servers
            .as_ref()
            .map_or_else(String::new, |ask| ask().active.0)
    }

    pub fn here(&self) -> Files {
        let _guard = self.lock.lock().unwrap();
        self.files()
    }

    /// With the lock held: it may say in a file whose it is.
    fn files(&self) -> Files {
        let servers = self.servers.as_ref().map(|ask| ask()).unwrap_or_default();
        let installs = self.server_file(&servers);
        let own = self.own.as_ref().and_then(|folder| folder());
        Files {
            played: own.map_or_else(|| installs.clone(), |folder| folder.join("state.json")),
            installs,
            server: servers.active.0,
        }
    }

    fn server_file(&self, servers: &Servers) -> PathBuf {
        let (id, url) = &servers.active;
        let folder = folder_name(id);
        if folder.is_empty() {
            return self.path.clone();
        }
        let saved = |id: &str| servers.ids.iter().any(|saved| saved == id);
        let same = |tag: &Value| {
            let kept = tag["url"].as_str().unwrap_or("");
            !kept.is_empty() && comparable_url(kept) == comparable_url(url)
        };
        // A server that was removed and added again has a new id.
        let mine = |tag: &Value| {
            let owner = tag["id"].as_str().unwrap_or("");
            owner == id || (!saved(owner) && same(tag))
        };
        let root = self.read(&self.path);
        if root["server"].is_null() {
            // From before servers were kept apart: they are taken for the
            // games of the one in use.  A file that can't be read stays.
            if self.path.exists() && !readable(&self.path) {
                return self.path.clone();
            }
            self.claim(&self.path, root, id, url);
            return self.path.clone();
        }
        if mine(&root["server"]) {
            self.claim(&self.path, root, id, url);
            return self.path.clone();
        }
        let path = self.others().join(&folder).join("state.json");
        if !path.exists() {
            let left = self.server_files().into_iter().find(|file| {
                let tag = self.read(file)["server"].take();
                !tag.is_null() && mine(&tag)
            });
            if let Some(left) = left {
                let _ = fs::create_dir_all(path.parent().unwrap_or(Path::new(".")));
                if fs::rename(&left, &path).is_err() {
                    return left;
                }
            }
        }
        if !path.exists() || readable(&path) {
            self.claim(&path, self.read(&path), id, url);
        }
        path
    }

    /// Say whose a file is, where it does not say so yet.
    fn claim(&self, path: &Path, mut data: Value, id: &str, url: &str) {
        let tag = json!({"id": id, "url": url});
        if data["server"] != tag {
            data["server"] = tag;
            self.write(path, &data);
        }
    }

    fn others(&self) -> PathBuf {
        self.path.with_file_name("servers")
    }

    /// The files of every server but the first.
    fn server_files(&self) -> Vec<PathBuf> {
        let folders = fs::read_dir(self.others()).into_iter().flatten().flatten();
        folders
            .map(|folder| folder.path().join("state.json"))
            .filter(|file| file.is_file())
            .collect()
    }

    /// A game another server put at one of these places.
    pub fn elsewhere(&self, places: &[PathBuf]) -> Option<Value> {
        let _guard = self.lock.lock().unwrap();
        let here = self.files().installs;
        let mut files = self.server_files();
        files.push(self.path.clone());
        files.iter().filter(|file| **file != here).find_map(|file| {
            let data = self.read(file);
            let mut entries = data["installs"].as_object()?.values();
            let there = |entry: &&Value| {
                let path = Path::new(entry["path"].as_str().unwrap_or(""));
                places.iter().any(|place| place == path) && is_live(entry)
            };
            entries.find(there).cloned()
        })
    }

    /// Take a game another server installed for this server's too.  One noted
    /// before servers were kept apart, under this number, was this server's.
    pub fn adopt(&self, rom: &Value, entry: &Value, platform: &str) -> Value {
        let path = entry["path"].as_str().unwrap_or("");
        let size = entry.get("size").and_then(as_int).unwrap_or(0);
        let taken = self.record_install(rom, path, size, platform);
        if entry["server"].is_null() && entry["rom_id"] == taken["rom_id"] {
            let _guard = self.lock.lock().unwrap();
            let here = self.files().installs;
            let key = taken["rom_id"].to_string();
            let mut files = self.server_files();
            files.push(self.path.clone());
            for file in files.iter().filter(|file| **file != here) {
                let mut data = self.read(file);
                if data["installs"][&key] == *entry {
                    if let Some(installs) = data["installs"].as_object_mut() {
                        installs.remove(&key);
                    }
                    self.write(file, &data);
                }
            }
        }
        taken
    }

    fn load(&self) -> Value {
        self.read(&self.files().installs)
    }

    /// The player's history and play time.
    fn load_played(&self) -> Value {
        self.read(&self.files().played)
    }

    fn read(&self, path: &Path) -> Value {
        let mut data = json!({"installs": {}, "history": [], "playtime": {}});
        let Ok(text) = fs::read_to_string(path) else {
            return data;
        };
        let Ok(Value::Object(stored)) = serde_json::from_str::<Value>(&text) else {
            return data;
        };
        if let Some(Value::Object(installs)) = stored.get("installs") {
            data["installs"] = Value::Object(installs.clone());
        }
        if let Some(Value::Array(history)) = stored.get("history") {
            data["history"] = Value::Array(history.clone());
        }
        if let Some(Value::Object(playtime)) = stored.get("playtime") {
            data["playtime"] = Value::Object(playtime.clone());
        }
        if let Some(server) = stored.get("server").filter(|server| server.is_object()) {
            data["server"] = server.clone();
        }
        data
    }

    fn save(&self, data: &Value) {
        self.write(&self.files().installs, data);
    }

    fn save_played(&self, data: &Value) {
        self.write(&self.files().played, data);
    }

    fn write(&self, path: &Path, data: &Value) {
        let directory = path.parent().unwrap_or(Path::new("."));
        let _ = fs::create_dir_all(directory);
        let temp = PathBuf::from(format!("{}.tmp", path.display()));
        let mut text = serde_json::to_string_pretty(data).unwrap_or_else(|_| "{}".to_string());
        text.push('\n');
        let written = fs::File::create(&temp)
            .and_then(|mut handle| handle.write_all(text.as_bytes()))
            .and_then(|_| fs::rename(&temp, path));
        let _ = written;
    }

    // -- installs ---------------------------------------------------------
    pub fn record_install(&self, rom: &Value, path: &str, size: i64, platform: &str) -> Value {
        self.record_install_in(&self.here(), rom, path, size, platform)
    }

    pub fn record_install_in(
        &self,
        files: &Files,
        rom: &Value,
        path: &str,
        size: i64,
        platform: &str,
    ) -> Value {
        let _guard = self.lock.lock().unwrap();
        let mut data = self.read(&files.installs);
        let rom_id = rom.get("id").and_then(as_int).unwrap_or(0);
        let cover = ["path_cover_large", "path_cover_small", "cover"]
            .iter()
            .map(|key| rom.get(*key).and_then(Value::as_str).unwrap_or(""))
            .find(|value| !value.is_empty())
            .unwrap_or("")
            .to_string();
        let slug = rom
            .get("platform_slug")
            .and_then(Value::as_str)
            .filter(|value| !value.is_empty())
            .or_else(|| rom.get("platform_fs_slug").and_then(Value::as_str))
            .unwrap_or("")
            .to_string();
        let mut entry = json!({
            "rom_id": rom_id,
            "name": rom.get("name").and_then(Value::as_str).unwrap_or(""),
            "platform": platform,
            "platform_slug": slug,
            "path": path,
            "size": size.max(0),
            "has_multiple_files": rom.get("has_multiple_files").map(truthy).unwrap_or(false),
            "cover": cover,
            "installed_at": now_stamp(),
        });
        if !files.server.is_empty() {
            entry["server"] = json!(files.server);
        }
        if let Some(installs) = data.get_mut("installs").and_then(Value::as_object_mut) {
            installs.insert(rom_id.to_string(), entry.clone());
        }
        self.write(&files.installs, &data);
        entry
    }

    pub fn install_for(&self, rom_id: i64) -> Option<Value> {
        let _guard = self.lock.lock().unwrap();
        let data = self.load();
        let entry = data.get("installs")?.get(rom_id.to_string())?.clone();
        let path = entry.get("path").and_then(Value::as_str).unwrap_or("");
        if !std::path::Path::new(path).exists() {
            return None;
        }
        Some(entry)
    }

    /// The live install and whether there is play time, for each id in turn:
    /// `install_for` and `has_playtime` for a whole page in one read.
    pub fn marks(&self, ids: &[i64]) -> Vec<(Option<Value>, bool)> {
        let _guard = self.lock.lock().unwrap();
        let (data, mine) = (self.load(), self.load_played());
        ids.iter()
            .map(|id| {
                let id = id.to_string();
                let installed = data["installs"].get(&id).filter(|entry| {
                    let path = entry.get("path").and_then(Value::as_str).unwrap_or("");
                    std::path::Path::new(path).exists()
                });
                let played = mine["playtime"][&id].get("played_secs").and_then(as_int);
                (installed.cloned(), played.unwrap_or(0) > 0)
            })
            .collect()
    }

    pub fn installs(&self) -> Vec<Value> {
        let _guard = self.lock.lock().unwrap();
        let data = self.load();
        let mut live: Vec<Value> = data
            .get("installs")
            .and_then(Value::as_object)
            .map(|installs| {
                installs
                    .values()
                    .filter(|entry| {
                        let path = entry.get("path").and_then(Value::as_str).unwrap_or("");
                        std::path::Path::new(path).exists()
                    })
                    .cloned()
                    .collect()
            })
            .unwrap_or_default();
        live.sort_by(|a, b| {
            let left = a.get("installed_at").and_then(Value::as_str).unwrap_or("");
            let right = b.get("installed_at").and_then(Value::as_str).unwrap_or("");
            right.cmp(left)
        });
        live
    }

    pub fn forget(&self, rom_id: i64) {
        let _guard = self.lock.lock().unwrap();
        let mut data = self.load();
        if let Some(installs) = data.get_mut("installs").and_then(Value::as_object_mut) {
            installs.remove(&rom_id.to_string());
        }
        self.save(&data);
    }

    pub fn repair(&self) -> usize {
        let _guard = self.lock.lock().unwrap();
        let mut data = self.load();
        let before = data
            .get("installs")
            .and_then(Value::as_object)
            .map(|installs| installs.len())
            .unwrap_or(0);
        let kept: Map<String, Value> = data
            .get("installs")
            .and_then(Value::as_object)
            .map(|installs| {
                installs
                    .iter()
                    .filter(|(_, entry)| {
                        let path = entry.get("path").and_then(Value::as_str).unwrap_or("");
                        std::path::Path::new(path).exists()
                    })
                    .map(|(key, value)| (key.clone(), value.clone()))
                    .collect()
            })
            .unwrap_or_default();
        let removed = before - kept.len();
        data["installs"] = Value::Object(kept);
        if removed > 0 {
            self.save(&data);
        }
        removed
    }

    // -- history ----------------------------------------------------------
    pub fn mark_played(&self, rom: &Value, platform: &str) {
        let _guard = self.lock.lock().unwrap();
        let mut data = self.load_played();
        let rom_id = rom.get("id").and_then(as_int).unwrap_or(0);
        let entry = json!({
            "rom_id": rom_id,
            "name": rom.get("name").and_then(Value::as_str).unwrap_or(""),
            "platform": platform,
            "played_at": now_stamp(),
        });
        let mut history: Vec<Value> = vec![entry.clone()];
        if let Some(Value::Array(existing)) = data.get("history") {
            history.extend(
                existing
                    .iter()
                    .filter(|item| item.get("rom_id").and_then(as_int) != Some(rom_id))
                    .cloned(),
            );
        }
        history.truncate(100);
        data["history"] = Value::Array(history);
        self.save_played(&data);
    }

    pub fn history(&self, limit: usize) -> Vec<Value> {
        let _guard = self.lock.lock().unwrap();
        let data = self.load_played();
        data.get("history")
            .and_then(Value::as_array)
            .map(|rows| rows.iter().take(limit).cloned().collect())
            .unwrap_or_default()
    }

    // -- play time --------------------------------------------------------
    pub fn record_playtime(
        &self,
        rom: &Value,
        started_at: i64,
        seconds: f64,
        ended_at: Option<i64>,
    ) -> Value {
        self.record_playtime_in(&self.here(), rom, started_at, seconds, ended_at)
    }

    pub fn record_playtime_in(
        &self,
        files: &Files,
        rom: &Value,
        started_at: i64,
        seconds: f64,
        ended_at: Option<i64>,
    ) -> Value {
        let rom_id = rom.get("id").and_then(as_int).unwrap_or(0);
        if rom_id <= 0 {
            return self.playtime_summary(rom_id);
        }
        let secs = seconds.round() as i64;
        if secs <= 0 {
            return self.playtime_summary(rom_id);
        }
        let _guard = self.lock.lock().unwrap();
        let mut data = self.read(&files.played);
        let key = rom_id.to_string();
        let entry = data
            .get("playtime")
            .and_then(|playtime| playtime.get(&key))
            .cloned()
            .unwrap_or_else(|| json!({}));
        let total = entry
            .get("played_secs")
            .and_then(as_int)
            .unwrap_or(0)
            .max(0);
        let mut sessions = entry
            .get("sessions")
            .map(clean_sessions)
            .unwrap_or_default();
        if secs >= MIN_PLAYTIME_SESSION {
            sessions.push((started_at, secs));
            sessions.sort();
            let len = sessions.len();
            if len > MAX_PLAYTIME_SESSIONS {
                sessions.drain(0..len - MAX_PLAYTIME_SESSIONS);
            }
        }
        let ended = ended_at.unwrap_or_else(now_seconds);
        let last = entry
            .get("last_played")
            .and_then(as_int)
            .unwrap_or(0)
            .max(0);
        let sessions_json: Vec<Value> = sessions
            .iter()
            .map(|(start, secs)| json!([start, secs]))
            .collect();
        if let Some(playtime) = data.get_mut("playtime").and_then(Value::as_object_mut) {
            playtime.insert(
                key,
                json!({
                    "played_secs": total + secs,
                    "last_played": last.max(ended),
                    "sessions": Value::Array(sessions_json),
                }),
            );
        }
        self.write(&files.played, &data);
        self.summary_from(&data, rom_id)
    }

    pub fn playtime_summary(&self, rom_id: i64) -> Value {
        let _guard = self.lock.lock().unwrap();
        let data = self.load_played();
        self.summary_from(&data, rom_id)
    }

    fn summary_from(&self, data: &Value, rom_id: i64) -> Value {
        let rid = if rom_id < 0 { 0 } else { rom_id };
        let entry = data
            .get("playtime")
            .and_then(|playtime| playtime.get(rid.to_string()))
            .cloned()
            .unwrap_or_else(|| json!({}));
        let sessions = entry
            .get("sessions")
            .map(clean_sessions)
            .unwrap_or_default();
        let played = entry
            .get("played_secs")
            .and_then(as_int)
            .unwrap_or(0)
            .max(0);
        let last = entry
            .get("last_played")
            .and_then(as_int)
            .unwrap_or(0)
            .max(0);
        let current = now_seconds();
        let week: i64 = sessions
            .iter()
            .filter(|(start, _)| *start >= current - 7 * 86_400)
            .map(|(_, secs)| *secs)
            .sum();
        let month: i64 = sessions
            .iter()
            .filter(|(start, _)| *start >= current - 30 * 86_400)
            .map(|(_, secs)| *secs)
            .sum();
        let recent: Vec<Value> = sessions
            .iter()
            .filter(|(start, _)| *start >= current - 31 * 86_400)
            .map(|(start, secs)| json!([start, secs]))
            .collect();
        json!({
            "rom_id": rid,
            "played_secs": played,
            "last_played": last,
            "sessions": sessions.len(),
            "longest": sessions.iter().map(|(_, secs)| *secs).max().unwrap_or(0),
            "week_secs": week,
            "month_secs": month,
            "recent": recent,
        })
    }

    pub fn has_playtime(&self, rom_id: i64) -> bool {
        let _guard = self.lock.lock().unwrap();
        let data = self.load_played();
        data.get("playtime")
            .and_then(|playtime| playtime.get(rom_id.to_string()))
            .and_then(|entry| entry.get("played_secs"))
            .and_then(as_int)
            .unwrap_or(0)
            > 0
    }

    pub fn reset_playtime(&self, rom_id: i64) -> Value {
        let _guard = self.lock.lock().unwrap();
        let mut data = self.load_played();
        let mut changed = false;
        if let Some(playtime) = data.get_mut("playtime").and_then(Value::as_object_mut) {
            if playtime.remove(&rom_id.to_string()).is_some() {
                changed = true;
            }
        }
        if let Some(Value::Array(history)) = data.get("history").cloned() {
            let kept: Vec<Value> = history
                .into_iter()
                .filter(|entry| entry.get("rom_id").and_then(as_int) != Some(rom_id))
                .collect();
            if kept.len() != data["history"].as_array().map(|a| a.len()).unwrap_or(0) {
                data["history"] = Value::Array(kept);
                changed = true;
            }
        }
        if changed {
            self.save_played(&data);
        }
        self.summary_from(&data, rom_id)
    }

    pub fn snapshot(&self) -> Value {
        json!({"installs": self.installs(), "history": self.history(12)})
    }
}

fn readable(path: &Path) -> bool {
    fs::read_to_string(path)
        .ok()
        .and_then(|text| serde_json::from_str::<Value>(&text).ok())
        .is_some_and(|data| data.is_object())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    fn scratch(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "rommarcade-core-state-{}-{}",
            name,
            std::process::id()
        ));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn rom(id: i64, name: &str) -> Value {
        json!({
            "id": id,
            "name": name,
            "platform_slug": "nes",
            "path_cover_large": "/assets/romm/resources/nes/box.png",
            "has_multiple_files": false,
        })
    }

    #[test]
    fn each_player_has_a_history_and_everyone_has_the_games() {
        let dir = scratch("players");
        let player = std::sync::Arc::new(Mutex::new(None::<PathBuf>));
        let asked = player.clone();
        let store = StateStore::new(Some(dir.join("state.json")))
            .with_own(move || asked.lock().unwrap().clone());
        let game = rom(1, "Game");
        store.record_install(&game, dir.to_str().unwrap(), 1, "nes");
        store.mark_played(&game, "nes");
        store.record_playtime(&game, 100, 60.0, None);

        *player.lock().unwrap() = Some(dir.join("bob"));
        assert!(store.install_for(1).is_some());
        assert!(store.history(9).is_empty());
        let marks = store.marks(&[1]);
        assert!(marks[0].0.is_some() && !marks[0].1);
        store.record_playtime(&game, 200, 30.0, None);
        assert_eq!(store.playtime_summary(1)["played_secs"], 30);
        store.reset_playtime(1);

        *player.lock().unwrap() = None;
        assert_eq!(store.playtime_summary(1)["played_secs"], 60);
        assert_eq!(store.history(9).len(), 1);
        assert_eq!(store.installs().len(), 1);
        fs::remove_dir_all(dir).unwrap();
    }

    fn two_servers(dir: &Path) -> (StateStore, std::sync::Arc<Mutex<Servers>>) {
        let servers = std::sync::Arc::new(Mutex::new(Servers {
            active: ("a".into(), "http://one".into()),
            ids: vec!["a".into(), "b".into()],
        }));
        let asked = servers.clone();
        let store = StateStore::new(Some(dir.join("state.json")))
            .with_servers(move || asked.lock().unwrap().clone());
        (store, servers)
    }

    fn go(servers: &Mutex<Servers>, id: &str, url: &str) {
        servers.lock().unwrap().active = (id.into(), url.into());
    }

    #[test]
    fn two_servers_with_the_same_number_keep_their_own_games() {
        let dir = scratch("servers");
        let path = dir.to_str().unwrap();
        // From before servers were kept apart.
        let old = StateStore::new(Some(dir.join("state.json")));
        old.record_install(&rom(7, "Zelda"), path, 1, "nes");
        old.record_playtime(&rom(7, "Zelda"), 100, 60.0, None);

        let (store, servers) = two_servers(&dir);
        assert_eq!(store.install_for(7).unwrap()["name"], "Zelda");
        let first = store.here();
        go(&servers, "b", "http://two");
        assert!(store.install_for(7).is_none());
        assert!(store.installs().is_empty() && !store.has_playtime(7));
        store.record_install(&rom(7, "Metroid"), path, 1, "nes");
        store.mark_played(&rom(7, "Metroid"), "nes");
        // What began on the first server ends there.
        store.record_playtime_in(&first, &rom(7, "Zelda"), 200, 30.0, None);
        store.record_install_in(&first, &rom(8, "Mario"), path, 1, "nes");
        assert!(!store.has_playtime(7) && store.install_for(8).is_none());

        go(&servers, "a", "http://one");
        assert_eq!(store.install_for(7).unwrap()["name"], "Zelda");
        assert_eq!(store.playtime_summary(7)["played_secs"], 90);
        assert!(store.history(9).is_empty() && store.install_for(8).is_some());
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn a_server_added_again_has_its_games_back_and_no_other_has_them() {
        let dir = scratch("servers-again");
        let path = dir.to_str().unwrap();
        let (store, servers) = two_servers(&dir);
        store.record_install(&rom(1, "First"), path, 1, "nes");
        go(&servers, "b", "http://two");
        store.record_install(&rom(1, "Second"), path, 1, "nes");
        // Both are removed; the one left alone does not get their games.
        servers.lock().unwrap().ids = vec!["c".into()];
        go(&servers, "c", "http://three");
        assert!(store.installs().is_empty());
        servers.lock().unwrap().ids = vec!["c".into(), "d".into(), "e".into()];
        go(&servers, "d", "http://one");
        assert_eq!(store.install_for(1).unwrap()["name"], "First");
        go(&servers, "e", "http://two/");
        assert_eq!(store.install_for(1).unwrap()["name"], "Second");
        // A new address for the same profile keeps them.
        go(&servers, "e", "http://moved");
        assert_eq!(store.install_for(1).unwrap()["name"], "Second");
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn a_state_file_that_cannot_be_read_is_not_written_over_by_looking() {
        let dir = scratch("servers-broken");
        fs::write(dir.join("state.json"), "{\"installs\": {").unwrap();
        let (store, _servers) = two_servers(&dir);
        assert!(store.installs().is_empty());
        let text = fs::read_to_string(dir.join("state.json")).unwrap();
        assert_eq!(text, "{\"installs\": {");
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn install_records_only_count_live_files_and_sort_newest_first() {
        let dir = scratch("installs");
        let store = StateStore::new(Some(dir.join("state.json")));
        let first = dir.join("first.nes");
        let second = dir.join("second.nes");
        fs::write(&first, b"one").unwrap();
        fs::write(&second, b"two").unwrap();
        store.record_install(&rom(1, "First"), first.to_str().unwrap(), 3, "nes");
        store.record_install(&rom(2, "Second"), second.to_str().unwrap(), 3, "nes");
        assert!(store.install_for(1).is_some());
        let installs = store.installs();
        assert_eq!(installs.len(), 2);
        fs::remove_file(&first).unwrap();
        assert!(store.install_for(1).is_none());
        assert_eq!(store.installs().len(), 1);
        assert_eq!(store.repair(), 1);
        let raw: Value =
            serde_json::from_str(&fs::read_to_string(dir.join("state.json")).unwrap()).unwrap();
        assert_eq!(raw["installs"].as_object().unwrap().len(), 1);
    }

    #[test]
    fn history_keeps_one_row_per_game_newest_first() {
        let dir = scratch("history");
        let store = StateStore::new(Some(dir.join("state.json")));
        store.mark_played(&rom(1, "First"), "nes");
        store.mark_played(&rom(2, "Second"), "nes");
        store.mark_played(&rom(1, "First"), "nes");
        let history = store.history(10);
        assert_eq!(history.len(), 2);
        assert_eq!(history[0]["rom_id"], json!(1));
        assert_eq!(history[1]["rom_id"], json!(2));
    }

    #[test]
    fn playtime_accumulates_and_resets() {
        let dir = scratch("playtime");
        let store = StateStore::new(Some(dir.join("state.json")));
        let now = now_seconds();
        store.record_playtime(&rom(5, "Five"), now - 300, 120.0, Some(now));
        store.record_playtime(&rom(5, "Five"), now - 60, 4.0, Some(now));
        let summary = store.playtime_summary(5);
        assert_eq!(summary["played_secs"], json!(124));
        assert_eq!(summary["sessions"], json!(1), "a 4 s run is not a session");
        assert_eq!(summary["longest"], json!(120));
        assert!(store.has_playtime(5));
        let reset = store.reset_playtime(5);
        assert_eq!(reset["played_secs"], json!(0));
        assert!(!store.has_playtime(5));
    }
}
