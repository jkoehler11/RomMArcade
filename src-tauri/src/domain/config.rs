//! Configuration store, ported from `rommarcade/config.py`.
//!
//! The file remains `config.json` under the XDG config directory, the schema is
//! unchanged (0.20.x `kiosk` migrated to `lock`; version 3 hands Start to the
//! game on a Steam Deck, see `start_exits_game`), and every write is atomic and
//! 0600.  The store is stateless across calls: each read loads
//! the file, so a write made by the Python service (or the browser UI) is seen
//! by the next Rust read without a restart.

use std::collections::HashMap;
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

use serde_json::{json, Map, Value};

use crate::domain::paths;

pub const CONFIG_VERSION: i64 = 3;
pub const DEFAULT_PORT: u16 = 8790;

pub const CONFIG_SECTIONS: [&str; 13] = [
    "web",
    "emulation",
    "library",
    "ui",
    "launch",
    "downloads",
    "save_sync",
    "highscores",
    "lock",
    "platforms",
    "hardware",
    "controller",
    "setup",
];

/// How a machine is played: the two cards of the first screen (#623).
pub const MACHINES: [&str; 2] = ["arcade", "desktop"];

/// What Big Picture's screensaver shows.
const SCREENSAVERS: [&str; 3] = ["off", "art", "videos"];

pub const KIOSK_SECRET_FIELDS: [&str; 3] = ["pin_salt", "pin_hash", "pin_set_at"];
pub const LOCK_FIELDS: [&str; 10] = [
    "enabled",
    "pin_salt",
    "pin_hash",
    "pin_set_at",
    "failed_attempts",
    "locked_until",
    "unlock_minutes",
    "idle_seconds",
    "platforms",
    "has_pin",
];
const HARDWARE_TIERS: [&str; 4] = ["auto", "pi4", "pi5", "desktop"];
const WINDOW_KEYS: [&str; 6] = ["x", "y", "width", "height", "maximized", "frameless"];
const CONTROLLER_PROFILES: [&str; 7] = [
    "auto",
    "xbox",
    "playstation",
    "nintendo",
    "arcade",
    "keyboard",
    "generic",
];
const MIGRATED_SEEN_VERSION: &str = "0.20.5";

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ConfigError(pub String);

impl std::fmt::Display for ConfigError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for ConfigError {}

/// Python truthiness, for the handful of defaults the config schema reads.
pub fn truthy(value: &Value) -> bool {
    match value {
        Value::Null => false,
        Value::Bool(flag) => *flag,
        Value::Number(number) => number.as_f64().map(|n| n != 0.0).unwrap_or(false),
        Value::String(text) => !text.is_empty(),
        Value::Array(items) => !items.is_empty(),
        Value::Object(map) => !map.is_empty(),
    }
}

/// Python `value in ("", None, [], 0, False)` — the "still unset" test `_migrate`
/// uses before copying a legacy kiosk field over a newer default.
fn emptyish(value: &Value) -> bool {
    match value {
        Value::Null => true,
        Value::String(text) => text.is_empty(),
        Value::Array(items) => items.is_empty(),
        Value::Number(number) => number.as_f64() == Some(0.0),
        Value::Bool(flag) => !*flag,
        Value::Object(_) => false,
    }
}

/// `str(value)` for the JSON scalars a config field can hold.
pub fn py_string(value: &Value) -> String {
    match value {
        Value::Null => String::new(),
        Value::String(text) => text.clone(),
        Value::Bool(true) => "True".to_string(),
        Value::Bool(false) => "False".to_string(),
        Value::Number(number) => number.to_string(),
        other => other.to_string(),
    }
}

pub fn default_config() -> Value {
    json!({
        "version": CONFIG_VERSION,
        "active_server": "",
        "servers": [],
        "web": {"port": DEFAULT_PORT, "bind": "127.0.0.1", "window": {}, "pad": {"bridge": true, "device": ""}},
        "emulation": {"enabled": true, "platform_emulators": {}},
        "library": {"mode": "", "root": "", "bios_root": ""},
        "ui": {"theme": "arcade", "sort": "name", "view": "grid", "last_seen_version": "", "start_big_picture": false, "app_theme": "", "big_picture_theme": "", "big_picture_videos": true, "big_picture_video_sound": false, "big_picture_screensaver": "art", "big_picture_screensaver_minutes": 5},
        "launch": {"detach": true, "keep_open": false, "display": "", "fullscreen": {}},
        "downloads": {"concurrency": 2, "from_romm": true},
        "save_sync": {
            "enabled": true,
            "play_gate": true,
            "conflicts": "block",
            "states_enabled": true,
            "devices": {},
        },
        "highscores": {
            "enabled": true,
            "decoder": "",
            "definitions": "",
            "java": "",
            "hiscore_dat": "",
        },
        "lock": {
            "enabled": false,
            "pin_salt": "",
            "pin_hash": "",
            "pin_set_at": "",
            "failed_attempts": 0,
            "locked_until": 0,
            "unlock_minutes": 10,
            "idle_seconds": 120,
            "platforms": [],
        },
        "platforms": {"hidden": []},
        "hardware": {"tier": "auto"},
        "controller": {"profile": "auto", "start_exits_game": start_exits_game()},
        // How this machine is played, picked on the first screen (#623).
        // `finished` is off from the first save of a first run to its last step.
        "setup": {"machine": "", "finished": true},
    })
}

/// Whether Start ends a game unless somebody says otherwise.  A cabinet wants
/// that; on a Steam Deck, Start is how most games begin.
pub fn start_exits_game() -> bool {
    static CABINET: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    let product = || std::fs::read_to_string("/sys/devices/virtual/dmi/id/product_name");
    *CABINET.get_or_init(|| !is_steam_deck(&product().unwrap_or_default()))
}

/// Before version 3 every install was given the cabinet's answer and saved it,
/// so a Steam Deck's is changed once.  After that it is whatever was chosen.
fn hand_over_start(root: &mut Map<String, Value>, cabinet: bool) {
    let version = root.get("version").and_then(Value::as_i64).unwrap_or(0);
    if cabinet || version >= 3 {
        return;
    }
    if let Some(controller) = root.get_mut("controller").and_then(Value::as_object_mut) {
        controller.insert("start_exits_game".to_string(), json!(false));
    }
}

/// Valve's names for the LCD and the OLED model.
fn is_steam_deck(product: &str) -> bool {
    ["Jupiter", "Galileo"].contains(&product.trim())
}

/// Deep merge: objects merge recursively, everything else (including arrays)
/// is replaced, like `config._merge`.
pub fn merge(base: &Value, patch: &Value) -> Value {
    match (base, patch) {
        (Value::Object(base_map), Value::Object(patch_map)) => {
            let mut out = base_map.clone();
            for (key, value) in patch_map {
                let merged = match out.get(key) {
                    Some(existing) if existing.is_object() && value.is_object() => {
                        merge(existing, value)
                    }
                    _ => value.clone(),
                };
                out.insert(key.clone(), merged);
            }
            Value::Object(out)
        }
        _ => patch.clone(),
    }
}

fn as_object_mut(value: &mut Value) -> Option<&mut Map<String, Value>> {
    value.as_object_mut()
}

/// `_migrate`: 0.20.x `kiosk` -> `lock`, drop the removed EmuDeck provider.
pub fn migrate(data: &mut Value) -> Value {
    let Some(root) = as_object_mut(data) else {
        return data.clone();
    };
    let legacy = root.remove("kiosk");
    if let Value::Object(legacy_map) = legacy.clone().unwrap_or(Value::Null) {
        let ui = root.entry("ui".to_string()).or_insert_with(|| json!({}));
        if let Some(ui_map) = ui.as_object_mut() {
            if !truthy(ui_map.get("last_seen_version").unwrap_or(&Value::Null)) {
                ui_map.insert(
                    "last_seen_version".to_string(),
                    Value::String(MIGRATED_SEEN_VERSION.to_string()),
                );
            }
        }
        let lock = root.entry("lock".to_string()).or_insert_with(|| json!({}));
        if let Some(lock_map) = lock.as_object_mut() {
            let established = lock_map.get("pin_hash").map(truthy).unwrap_or(false);
            for (key, value) in legacy_map {
                if matches!(value, Value::Null) || value == Value::String(String::new()) {
                    continue;
                }
                if key == "platforms" && !truthy(&value) {
                    continue;
                }
                if established {
                    let current = lock_map.get(&key).cloned().unwrap_or(Value::Null);
                    if !emptyish(&current) {
                        continue;
                    }
                }
                lock_map.insert(key, value);
            }
        }
    }
    if let Some(Value::Array(servers)) = root.get_mut("servers") {
        name_servers(servers);
    }
    hand_over_start(root, start_exits_game());
    root.insert("version".to_string(), json!(CONFIG_VERSION));
    root.remove("emudeck");
    if let Some(Value::Object(emulation)) = root.get_mut("emulation") {
        emulation.remove("provider");
        emulation.remove("fallback_to_emudeck");
    }
    data.clone()
}

/// Give every stored server something to be shown and removed by (#206).  A
/// config edited by hand can hold an entry with no id, or one that is only an
/// address; none of them is dropped without a word.
fn name_servers(servers: &mut [Value]) {
    for index in 0..servers.len() {
        if !servers[index].is_object() {
            servers[index] = json!({"url": py_string(&servers[index])});
        }
        if servers[index]["id"]
            .as_str()
            .is_some_and(|id| !id.is_empty())
        {
            continue;
        }
        // The same every time the file is read, until something saves it.
        let taken = |id: &str| servers.iter().any(|server| server["id"] == *id);
        let id = (index + 1..)
            .map(|number| format!("server-{number}"))
            .find(|id| !taken(id))
            .unwrap_or_default();
        servers[index]["id"] = json!(id);
    }
}

fn slug_list(value: &Value) -> Vec<Value> {
    let candidates: Vec<String> = match value {
        Value::String(text) => text
            .split(|c: char| c == ',' || c.is_whitespace())
            .filter(|part| !part.is_empty())
            .map(|part| part.to_string())
            .collect(),
        Value::Array(items) => items.iter().map(py_string).collect(),
        _ => return Vec::new(),
    };
    let mut out: Vec<String> = Vec::new();
    for raw in candidates {
        let slug = raw.trim().to_lowercase();
        if slug.is_empty() || slug.len() > 64 || !slug_matches(&slug) || out.contains(&slug) {
            continue;
        }
        out.push(slug);
    }
    out.into_iter().map(Value::String).collect()
}

fn slug_matches(slug: &str) -> bool {
    let mut chars = slug.chars();
    match chars.next() {
        Some(first) if first.is_ascii_lowercase() || first.is_ascii_digit() => {}
        _ => return false,
    }
    chars.all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || matches!(c, '.' | '_' | '-'))
}

fn emulator_key_matches(key: &str) -> bool {
    slug_matches(key)
}

/// `<server id>:<rom id>`: two servers give different games the same id.
fn game_key_matches(key: &str) -> bool {
    key.rsplit_once(':')
        .is_some_and(|(_, rom)| rom.parse::<i64>().is_ok_and(|id| id > 0))
}

fn emulator_value_matches(value: &str) -> bool {
    let mut chars = value.chars();
    match chars.next() {
        Some(first) if first.is_ascii_alphanumeric() => {}
        _ => return false,
    }
    value.len() <= 64
        && chars.all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '+' | '-'))
}

fn as_clamped_int(value: &Value) -> Option<i64> {
    match value {
        Value::Number(number) => number.as_i64().or_else(|| {
            number
                .as_f64()
                .filter(|f| f.fract() == 0.0)
                .map(|f| f as i64)
        }),
        Value::String(text) => text.trim().parse::<i64>().ok(),
        Value::Bool(true) => Some(1),
        Value::Bool(false) => Some(0),
        _ => None,
    }
}

/// `_sanitize`: keep a browser-supplied section to the shape its readers expect.
pub fn sanitize(section: &str, value: &Value) -> Value {
    let mut clean: Map<String, Value> = match value {
        Value::Object(map) => map.clone(),
        _ => Map::new(),
    };
    // The PIN write guard is keyed on the field, not the section name.
    for field in KIOSK_SECRET_FIELDS {
        clean.remove(field);
    }
    match section {
        "emulation" => {
            let mut out = Map::new();
            out.insert(
                "enabled".to_string(),
                Value::Bool(truthy(clean.get("enabled").unwrap_or(&Value::Bool(true)))),
            );
            if let Some(Value::Object(table)) = value.get("platform_emulators") {
                let mut choices = Map::new();
                for (platform, emulator) in table {
                    let key = platform.trim().to_lowercase();
                    let chosen = py_string(emulator).trim().to_string();
                    if emulator_key_matches(&key) && emulator_value_matches(&chosen) {
                        choices.insert(key, Value::String(chosen));
                    }
                }
                if !choices.is_empty() {
                    out.insert("platform_emulators".to_string(), Value::Object(choices));
                }
            }
            if let Some(Value::Object(table)) = value.get("game_emulators") {
                let mut choices = Map::new();
                for (game, emulator) in table {
                    let chosen = py_string(emulator).trim().to_string();
                    if game_key_matches(game) && emulator_value_matches(&chosen) {
                        choices.insert(game.clone(), Value::String(chosen));
                    }
                }
                if !choices.is_empty() {
                    out.insert("game_emulators".to_string(), Value::Object(choices));
                }
            }
            return Value::Object(out);
        }
        "platforms" => {
            clean.insert(
                "hidden".to_string(),
                Value::Array(slug_list(
                    clean.get("hidden").unwrap_or(&Value::Array(vec![])),
                )),
            );
        }
        "lock" => {
            if let Some(platforms) = clean.get("platforms").cloned() {
                clean.insert("platforms".to_string(), Value::Array(slug_list(&platforms)));
            }
            if let Some(enabled) = clean.get("enabled").cloned() {
                clean.insert("enabled".to_string(), Value::Bool(truthy(&enabled)));
            }
            for (field, low, high) in [
                ("unlock_minutes", 1, 240),
                ("failed_attempts", 0, 1000),
                ("idle_seconds", 0, 3600),
            ] {
                if let Some(raw) = clean.get(field).cloned() {
                    match as_clamped_int(&raw) {
                        Some(number) => {
                            clean.insert(field.to_string(), json!(number.clamp(low, high)));
                        }
                        None => {
                            clean.remove(field);
                        }
                    }
                }
            }
        }
        "highscores" => {
            let source = match value {
                Value::Object(map) => map.clone(),
                _ => Map::new(),
            };
            let mut out = Map::new();
            out.insert(
                "enabled".to_string(),
                Value::Bool(truthy(source.get("enabled").unwrap_or(&Value::Bool(true)))),
            );
            for field in ["decoder", "definitions", "java", "hiscore_dat"] {
                let text = py_string(source.get(field).unwrap_or(&Value::Null))
                    .trim()
                    .chars()
                    .take(1024)
                    .collect::<String>();
                out.insert(field.to_string(), Value::String(text));
            }
            return Value::Object(out);
        }
        "hardware" => {
            let tier = py_string(clean.get("tier").unwrap_or(&Value::Null))
                .trim()
                .to_lowercase();
            let tier = if HARDWARE_TIERS.contains(&tier.as_str()) {
                tier
            } else {
                "auto".to_string()
            };
            return json!({ "tier": tier });
        }
        // `machine` is "arcade", "desktop" or "" (not chosen yet, #623).
        "setup" => {
            // Only what was sent: the rest of the section stays as stored.
            let mut out = Map::new();
            if let Some(raw) = clean.get("machine") {
                let machine = py_string(raw).trim().to_lowercase();
                let known = MACHINES.contains(&machine.as_str());
                out.insert("machine".into(), json!(if known { &machine } else { "" }));
            }
            if let Some(raw) = clean.get("finished") {
                out.insert("finished".into(), json!(truthy(raw)));
            }
            return Value::Object(out);
        }
        "ui" => {
            for flag in [
                "start_big_picture",
                "big_picture_videos",
                "big_picture_video_sound",
            ] {
                if let Some(raw) = clean.get(flag).cloned() {
                    clean.insert(flag.to_string(), Value::Bool(truthy(&raw)));
                }
            }
            if let Some(raw) = clean.get("big_picture_screensaver").cloned() {
                let shows = raw.as_str().unwrap_or("").trim().to_lowercase();
                let known = SCREENSAVERS.contains(&shows.as_str());
                let shows = if known { &shows } else { "art" };
                clean.insert("big_picture_screensaver".into(), json!(shows));
            }
            if let Some(raw) = clean.get("big_picture_screensaver_minutes").cloned() {
                match as_clamped_int(&raw) {
                    Some(number) => clean.insert(
                        "big_picture_screensaver_minutes".into(),
                        json!(number.clamp(1, 240)),
                    ),
                    None => clean.remove("big_picture_screensaver_minutes"),
                };
            }
            // A folder in `themes/`; "" is the theme RomMArcade comes with.
            for name in ["app_theme", "big_picture_theme"] {
                if let Some(raw) = clean.get(name).cloned() {
                    let id = raw.as_str().unwrap_or("").trim();
                    let id = if super::themes::is_id(id) { id } else { "" };
                    clean.insert(name.to_string(), json!(id));
                }
            }
        }
        "controller" => {
            let profile = py_string(clean.get("profile").unwrap_or(&Value::Null))
                .trim()
                .to_lowercase();
            let profile = if CONTROLLER_PROFILES.contains(&profile.as_str()) {
                profile
            } else {
                "auto".to_string()
            };
            let start_exits = clean.get("start_exits_game").map(truthy);
            let start_exits = start_exits.unwrap_or_else(start_exits_game);
            return json!({"profile": profile, "start_exits_game": start_exits});
        }
        "downloads" => {
            if let Some(raw) = clean.get("from_romm").cloned() {
                clean.insert("from_romm".to_string(), Value::Bool(truthy(&raw)));
            }
        }
        "launch" => {
            if let Some(Value::Object(table)) = clean.get("fullscreen").cloned() {
                let mut out = Map::new();
                for (name, value) in table {
                    let name = name.trim().to_lowercase();
                    if name.is_empty() {
                        continue;
                    }
                    out.insert(name, Value::Bool(truthy(&value)));
                }
                clean.insert("fullscreen".to_string(), Value::Object(out));
            }
        }
        "web" => {
            if let Some(Value::Object(pad)) = clean.get("pad").cloned() {
                let bridge = pad.get("bridge").map(truthy).unwrap_or(true);
                let device = pad.get("device").and_then(Value::as_str).unwrap_or("");
                clean.insert(
                    "pad".to_string(),
                    json!({"bridge": bridge, "device": device.trim()}),
                );
            }
            if let Some(Value::Object(window)) = clean.get("window").cloned() {
                let mut kept = Map::new();
                for key in WINDOW_KEYS {
                    let Some(raw) = window.get(key) else { continue };
                    if matches!(key, "maximized" | "fullscreen" | "frameless") {
                        kept.insert(key.to_string(), Value::Bool(truthy(raw)));
                        continue;
                    }
                    let Some(number) = as_clamped_int(raw) else {
                        continue;
                    };
                    if matches!(key, "width" | "height") {
                        if (480..=10_000).contains(&number) {
                            kept.insert(key.to_string(), json!(number));
                        }
                    } else {
                        kept.insert(key.to_string(), json!(number));
                    }
                }
                clean.insert("window".to_string(), Value::Object(kept));
            }
        }
        _ => {}
    }
    Value::Object(clean)
}

pub fn normalize_url(raw: &str) -> Result<String, ConfigError> {
    let text = raw.trim();
    if text.is_empty() {
        return Err(ConfigError("A RomM server URL is required.".to_string()));
    }
    if text
        .chars()
        .any(|c| (c as u32) < 0x20 || (c as u32) == 0x7f)
    {
        return Err(ConfigError(
            "The server URL can't contain control characters.".to_string(),
        ));
    }
    let has_scheme = {
        let bytes = text.as_bytes();
        let mut ok = false;
        if bytes[0].is_ascii_alphabetic() {
            let mut idx = 1;
            while idx < bytes.len()
                && (bytes[idx].is_ascii_alphanumeric() || matches!(bytes[idx], b'+' | b'.' | b'-'))
            {
                idx += 1;
            }
            ok = text[idx..].starts_with("://");
        }
        ok
    };
    let with_scheme = if has_scheme {
        text.to_string()
    } else {
        let host_part = text.split('/').next().unwrap_or(text).to_string();
        let local = host_part.starts_with("localhost")
            || host_part.starts_with("127.")
            || host_part.starts_with("[::1]")
            || is_ipv4_with_optional_port(&host_part)
            || host_part.ends_with(".local");
        format!("{}{}", if local { "http://" } else { "https://" }, text)
    };
    let invalid = || ConfigError("The server URL is not a valid web address.".to_string());
    let scheme_end = with_scheme.find("://").ok_or_else(invalid)?;
    let scheme = with_scheme[..scheme_end].to_lowercase();
    if scheme != "http" && scheme != "https" {
        return Err(ConfigError(
            "The server URL must start with http:// or https://.".to_string(),
        ));
    }
    let rest = &with_scheme[scheme_end + 3..];
    let (before_fragment, _fragment) = match rest.find('#') {
        Some(idx) => (&rest[..idx], &rest[idx + 1..]),
        None => (rest, ""),
    };
    let (authority, path_query) = match before_fragment.find(['/', '?']) {
        Some(idx) => (&before_fragment[..idx], &before_fragment[idx..]),
        None => (before_fragment, ""),
    };
    if authority.is_empty() {
        return Err(ConfigError(
            "The server URL is missing a host name.".to_string(),
        ));
    }
    if authority.chars().any(|c| c.is_whitespace()) || path_query.chars().any(|c| c.is_whitespace())
    {
        return Err(ConfigError(
            "The server URL can't contain spaces. Replace each space with %20.".to_string(),
        ));
    }
    let (path, query) = match path_query.find('?') {
        Some(idx) => (&path_query[..idx], &path_query[idx..]),
        None => (path_query, ""),
    };
    // Host/port validation mirrors `urlsplit(...).hostname` / `.port`.
    let hostport = authority.rsplit('@').next().unwrap_or(authority);
    let (host, port) = if let Some(inner) = hostport.strip_prefix('[') {
        let end = inner.find(']').ok_or_else(invalid)?;
        let host = &hostport[..end + 2];
        let tail = &hostport[end + 2..];
        let port = if tail.is_empty() {
            None
        } else if let Some(rest) = tail.strip_prefix(':') {
            Some(rest)
        } else {
            return Err(invalid());
        };
        (host, port)
    } else {
        match hostport.rsplit_once(':') {
            Some((host, port)) => (host, Some(port)),
            None => (hostport, None),
        }
    };
    if host.is_empty() {
        return Err(ConfigError(
            "The server URL is missing a host name.".to_string(),
        ));
    }
    if let Some(port) = port {
        if !port.is_empty() {
            let number: u32 = port.parse().map_err(|_| invalid())?;
            if number > 65535 {
                return Err(invalid());
            }
        }
    }
    let host_for_labels = host.trim_start_matches('[').trim_end_matches(']');
    let trimmed_host = host_for_labels.trim_end_matches('.');
    if !trimmed_host.is_empty() && trimmed_host.split('.').any(|label| label.is_empty()) {
        return Err(ConfigError(
            "The server URL has an empty part in its host name.".to_string(),
        ));
    }
    let mut clean_path = path.trim_end_matches('/').to_string();
    if clean_path.to_lowercase().ends_with("/api") {
        clean_path.truncate(clean_path.len() - 4);
        clean_path = clean_path.trim_end_matches('/').to_string();
    }
    let mut clean = format!("{}://{}{}{}", scheme, authority, clean_path, query);
    while clean.ends_with('/') {
        clean.pop();
    }
    Ok(clean)
}

fn is_ipv4_with_optional_port(host_part: &str) -> bool {
    let (host, port) = match host_part.rsplit_once(':') {
        Some((host, port)) => (host, Some(port)),
        None => (host_part, None),
    };
    if let Some(port) = port {
        if port.is_empty() || !port.chars().all(|c| c.is_ascii_digit()) {
            return false;
        }
    }
    let parts: Vec<&str> = host.split('.').collect();
    parts.len() == 4
        && parts.iter().all(|part| {
            !part.is_empty()
                && part.len() <= 3
                && part.chars().all(|c| c.is_ascii_digit())
                && part.parse::<u16>().map(|n| n <= 255).unwrap_or(false)
        })
}

pub fn comparable_url(raw: &str) -> String {
    normalize_url(raw).unwrap_or_default()
}

pub fn validate_auth(auth: Option<&Value>) -> Result<Value, ConfigError> {
    let Some(value) = auth else {
        return Ok(json!({"mode": "none"}));
    };
    if value.is_null() {
        return Ok(json!({"mode": "none"}));
    }
    let Some(map) = value.as_object() else {
        return Err(ConfigError("Authentication must be an object.".to_string()));
    };
    let mode_raw = map.get("mode").cloned().unwrap_or(Value::Null);
    let mode = if truthy(&mode_raw) {
        py_string(&mode_raw).trim().to_lowercase()
    } else {
        "none".to_string()
    };
    match mode.as_str() {
        "token" | "bearer" | "api" | "api-token" => {
            let token = py_string(map.get("token").unwrap_or(&Value::Null))
                .trim()
                .to_string();
            if token.is_empty() {
                return Err(ConfigError("A client token is required.".to_string()));
            }
            Ok(json!({"mode": "token", "token": token}))
        }
        "password" | "basic" => {
            let username = py_string(map.get("username").unwrap_or(&Value::Null))
                .trim()
                .to_string();
            let password = py_string(map.get("password").unwrap_or(&Value::Null));
            if username.is_empty() {
                return Err(ConfigError("A username is required.".to_string()));
            }
            if password.is_empty() {
                return Err(ConfigError("A password is required.".to_string()));
            }
            Ok(json!({"mode": "password", "username": username, "password": password}))
        }
        "none" => Ok(json!({"mode": "none"})),
        other => Err(ConfigError(format!(
            "Unsupported authentication mode: {other}"
        ))),
    }
}

fn base64_encode(input: &[u8]) -> String {
    const ALPHABET: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::new();
    for chunk in input.chunks(3) {
        let b0 = chunk[0] as u32;
        let b1 = *chunk.get(1).unwrap_or(&0) as u32;
        let b2 = *chunk.get(2).unwrap_or(&0) as u32;
        let triple = (b0 << 16) | (b1 << 8) | b2;
        out.push(ALPHABET[((triple >> 18) & 63) as usize] as char);
        out.push(ALPHABET[((triple >> 12) & 63) as usize] as char);
        if chunk.len() > 1 {
            out.push(ALPHABET[((triple >> 6) & 63) as usize] as char);
        } else {
            out.push('=');
        }
        if chunk.len() > 2 {
            out.push(ALPHABET[(triple & 63) as usize] as char);
        } else {
            out.push('=');
        }
    }
    out
}

/// The account in use on a server, when it is one that has its own folders.
pub fn own_account(server: &Value) -> Option<i64> {
    let user = server["account"].as_i64()?;
    let mut rows = server["accounts"].as_array()?.iter();
    rows.any(|row| row["id"] == user && row["own"] == true)
        .then_some(user)
}

/// A short name for a sign-in that gives away neither token nor password:
/// what RomM knows this machine as depends on how it signed in.
pub fn sign_in_name(auth: &Value) -> String {
    use sha2::{Digest, Sha256};
    let mode = auth["mode"].as_str().unwrap_or("none");
    let who = ["token", "username"]
        .iter()
        .find_map(|key| auth[*key].as_str())
        .unwrap_or("");
    let digest = Sha256::digest(format!("{mode}:{who}"));
    digest[..6]
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect()
}

pub fn auth_headers(auth: &Value) -> Vec<(String, String)> {
    match auth.get("mode").and_then(Value::as_str) {
        Some("token") => vec![(
            "Authorization".to_string(),
            format!(
                "Bearer {}",
                py_string(auth.get("token").unwrap_or(&Value::Null))
            ),
        )],
        Some("password") => {
            let raw = format!(
                "{}:{}",
                py_string(auth.get("username").unwrap_or(&Value::Null)),
                py_string(auth.get("password").unwrap_or(&Value::Null))
            );
            vec![(
                "Authorization".to_string(),
                format!("Basic {}", base64_encode(raw.as_bytes())),
            )]
        }
        _ => Vec::new(),
    }
}

pub fn mask_secret(secret: &str) -> String {
    if secret.is_empty() {
        return String::new();
    }
    let count = (secret.chars().count() / 3).clamp(4, 12);
    "•".repeat(count)
}

fn pretty_host(url: &str) -> String {
    let rest = url.split("://").nth(1).unwrap_or(url);
    let authority = rest.split(['/', '?', '#']).next().unwrap_or(rest);
    if authority.is_empty() {
        url.to_string()
    } else {
        authority.to_string()
    }
}

/// UTC timestamp in Python's `datetime.now(timezone.utc).isoformat(timespec="seconds")`
/// shape: `2026-12-17T16:00:00+00:00`.
pub fn now_utc_iso() -> String {
    let seconds = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0);
    format_utc_iso(seconds)
}

pub fn format_utc_iso(seconds: i64) -> String {
    let days = seconds.div_euclid(86_400);
    let secs = seconds.rem_euclid(86_400);
    let (year, month, day) = civil_from_days(days);
    format!(
        "{:04}-{:02}-{:02}T{:02}:{:02}:{:02}+00:00",
        year,
        month,
        day,
        secs / 3600,
        (secs % 3600) / 60,
        secs % 60
    )
}

fn civil_from_days(days: i64) -> (i64, i64, i64) {
    // Howard Hinnant's days -> civil date algorithm (proleptic Gregorian).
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

#[derive(Debug)]
pub struct ConfigStore {
    path: PathBuf,
    lock: Mutex<()>,
}

impl ConfigStore {
    pub fn new(path: Option<PathBuf>) -> Self {
        ConfigStore {
            path: path.unwrap_or_else(paths::config_path),
            lock: Mutex::new(()),
        }
    }

    pub fn path(&self) -> &Path {
        &self.path
    }

    fn load_from_disk(&self) -> Value {
        let mut data = default_config();
        if self.path.exists() {
            if let Ok(text) = fs::read_to_string(&self.path) {
                match serde_json::from_str::<Value>(&text) {
                    Ok(Value::Object(stored)) => {
                        let mut merged = merge(&data, &Value::Object(stored));
                        data = migrate(&mut merged);
                    }
                    Ok(_) => {}
                    Err(_) => {
                        let _ = fs::rename(&self.path, self.path.with_extension("json.broken"));
                    }
                }
            }
        }
        data
    }

    fn write(&self, data: &Value) -> Result<(), ConfigError> {
        let directory = self.path.parent().unwrap_or(Path::new("."));
        fs::create_dir_all(directory)
            .map_err(|error| ConfigError(format!("Could not create config folder: {error}")))?;
        let _ = fs::create_dir_all(paths::data_dir());
        // Mirror the whole lock section under the old name for one release so
        // an older build never ratifies an unlock on a downgrade.
        let document = match data {
            Value::Object(root) => {
                let mut document = root.clone();
                if let Some(Value::Object(lock)) = root.get("lock") {
                    let mut mirror = Map::new();
                    for field in LOCK_FIELDS {
                        if let Some(value) = lock.get(field) {
                            mirror.insert(field.to_string(), value.clone());
                        }
                    }
                    document.insert("kiosk".to_string(), Value::Object(mirror));
                }
                Value::Object(document)
            }
            other => other.clone(),
        };
        let temp = PathBuf::from(format!("{}.tmp", self.path.display()));
        let mut text = serde_json::to_string_pretty(&document)
            .map_err(|error| ConfigError(error.to_string()))?;
        text.push('\n');
        {
            let mut handle = fs::File::create(&temp)
                .map_err(|error| ConfigError(format!("Could not write config: {error}")))?;
            handle
                .write_all(text.as_bytes())
                .map_err(|error| ConfigError(format!("Could not write config: {error}")))?;
            handle
                .sync_all()
                .map_err(|error| ConfigError(format!("Could not write config: {error}")))?;
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                let _ = fs::set_permissions(&temp, fs::Permissions::from_mode(0o600));
            }
        }
        fs::rename(&temp, &self.path)
            .map_err(|error| ConfigError(format!("Could not replace config: {error}")))
    }

    pub fn get(&self) -> Value {
        let _guard = self.lock.lock().unwrap();
        self.load_from_disk()
    }

    pub fn active_server(&self) -> Option<Value> {
        let data = self.get();
        let active = data
            .get("active_server")
            .and_then(Value::as_str)
            .unwrap_or("");
        data.get("servers")
            .and_then(Value::as_array)?
            .iter()
            .find(|server| server.get("id").and_then(Value::as_str) == Some(active))
            .cloned()
    }

    /// The saved server at an address, however it was typed.
    pub fn server_at(&self, url: &str) -> Option<Value> {
        let wanted = comparable_url(&normalize_url(url).ok()?);
        let data = self.get();
        let mut servers = data["servers"].as_array()?.iter();
        let found = servers.find(|server| {
            let stored = server["url"].as_str().unwrap_or("");
            !stored.is_empty() && comparable_url(stored) == wanted
        });
        found.cloned()
    }

    /// The config as the browser may see it: secrets masked, PIN absent.
    /// Whether the window opens on Big Picture: the setting is on and there
    /// is a server to show (#623).  A machine still in setup opens the setup
    /// screen, which is where the setting was going to lead anyway.
    pub fn start_big_picture(&self) -> bool {
        let data = self.get();
        let on = data
            .pointer("/ui/start_big_picture")
            .map(truthy)
            .unwrap_or(false);
        on && self.active_server().is_some()
    }

    /// Whether the window opens on the setup: there is no server, or the setup
    /// that saved one was closed before its last step (#268).
    pub fn needs_setup(&self) -> bool {
        let data = self.get();
        let finished = data.pointer("/setup/finished").is_none_or(truthy);
        !finished || self.active_server().is_none()
    }

    /// Whether the kiosk lock has a PIN; without one it refuses nothing.
    pub fn has_lock_pin(&self) -> bool {
        let data = self.get();
        let pin = data.pointer("/lock/pin_hash").and_then(Value::as_str);
        pin.is_some_and(|pin| !pin.is_empty())
    }

    /// The `web.window` object as stored (#643): what the window geometry
    /// reader parses.  `{}` when the window has never been sized.
    pub fn window_geometry(&self) -> Value {
        self.get()
            .pointer("/web/window")
            .cloned()
            .unwrap_or_else(|| json!({}))
    }

    /// Persist the main window's outer rect and maximised bit in `web.window`
    /// (#643), keeping keys this does not own (`frameless`).
    ///
    /// A `None` key stays as stored: a maximised window writes only the bit, so
    /// the restored rect survives, and a Wayland session has no position to
    /// remember.
    pub fn set_window_geometry(
        &self,
        x: Option<f64>,
        y: Option<f64>,
        width: Option<f64>,
        height: Option<f64>,
        maximized: bool,
    ) -> Result<(), ConfigError> {
        let rounded = |value: Option<f64>| -> Option<i64> {
            value
                .filter(|number| number.is_finite())
                .map(|number| number.round() as i64)
        };
        let x = rounded(x);
        let y = rounded(y);
        let width = rounded(width);
        let height = rounded(height);
        self.with_data(|data| {
            let Some(root) = data.as_object_mut() else {
                return Ok(());
            };
            let web = root
                .entry("web".to_string())
                .or_insert_with(|| Value::Object(Map::new()));
            let Some(web_map) = web.as_object_mut() else {
                return Ok(());
            };
            let window = web_map
                .entry("window".to_string())
                .or_insert_with(|| Value::Object(Map::new()));
            if !window.is_object() {
                *window = Value::Object(Map::new());
            }
            let Some(map) = window.as_object_mut() else {
                return Ok(());
            };
            for (key, value) in [("x", x), ("y", y), ("width", width), ("height", height)] {
                if let Some(number) = value {
                    map.insert(key.to_string(), json!(number));
                }
            }
            map.insert("maximized".to_string(), Value::Bool(maximized));
            Ok(())
        })
    }

    pub fn masked(&self) -> Value {
        let raw = self.get();
        let mut data = raw.clone();
        let servers = raw
            .get("servers")
            .and_then(Value::as_array)
            .cloned()
            .unwrap_or_default();
        if let Some(Value::Array(items)) = data.get_mut("servers") {
            for (index, server) in items.iter_mut().enumerate() {
                let Some(map) = server.as_object_mut() else {
                    continue;
                };
                // An address that can't be used says why, on its own row (#206).
                let url = map.get("url").map(py_string).unwrap_or_default();
                if let Err(error) = normalize_url(&url) {
                    map.insert("url".to_string(), Value::String(url));
                    map.insert("problem".to_string(), Value::String(error.0));
                }
                if let Some(Value::Array(rows)) = map.get_mut("accounts") {
                    for row in rows.iter_mut() {
                        *row = json!({"id": row["id"], "name": row["name"], "own": row["own"]});
                    }
                }
                let Some(Value::Object(auth)) = map.get_mut("auth") else {
                    continue;
                };
                let mode = auth
                    .get("mode")
                    .and_then(Value::as_str)
                    .unwrap_or("")
                    .to_string();
                let raw_auth = servers
                    .get(index)
                    .and_then(|entry| entry.get("auth"))
                    .cloned()
                    .unwrap_or(Value::Null);
                match mode.as_str() {
                    "token" => {
                        let raw_token = raw_auth.get("token").map(truthy).unwrap_or(false);
                        let masked = mask_secret(
                            auth.get("token")
                                .map(py_string)
                                .unwrap_or_default()
                                .as_str(),
                        );
                        auth.insert("token".to_string(), Value::String(masked));
                        auth.insert("has_secret".to_string(), Value::Bool(raw_token));
                    }
                    "password" => {
                        let raw_password = raw_auth.get("password").map(truthy).unwrap_or(false);
                        let masked = mask_secret(
                            auth.get("password")
                                .map(py_string)
                                .unwrap_or_default()
                                .as_str(),
                        );
                        auth.insert("password".to_string(), Value::String(masked));
                        auth.insert("has_secret".to_string(), Value::Bool(raw_password));
                    }
                    _ => {
                        auth.insert("has_secret".to_string(), Value::Bool(false));
                    }
                }
            }
        }
        if let Some(root) = data.as_object_mut() {
            for section in root.values_mut() {
                let Some(map) = section.as_object_mut() else {
                    continue;
                };
                if !KIOSK_SECRET_FIELDS
                    .iter()
                    .any(|field| map.contains_key(*field))
                {
                    continue;
                }
                let has_pin = map.get("pin_hash").map(truthy).unwrap_or(false);
                for field in KIOSK_SECRET_FIELDS {
                    map.remove(field);
                }
                map.insert("has_pin".to_string(), Value::Bool(has_pin));
            }
            if let Some(lock) = root.get("lock").cloned() {
                if lock.is_object() {
                    root.insert("kiosk".to_string(), lock);
                }
            }
        }
        data
    }

    fn with_data<T>(
        &self,
        mutate: impl FnOnce(&mut Value) -> Result<T, ConfigError>,
    ) -> Result<T, ConfigError> {
        let _guard = self.lock.lock().unwrap();
        let mut data = self.load_from_disk();
        let out = mutate(&mut data)?;
        self.write(&data)?;
        Ok(out)
    }

    fn find_server_index(data: &Value, server_id: &str) -> Option<usize> {
        data.get("servers")?
            .as_array()?
            .iter()
            .position(|server| server.get("id").and_then(Value::as_str) == Some(server_id))
    }

    pub fn add_server(
        &self,
        url: &str,
        auth: Option<&Value>,
        name: &str,
        make_active: bool,
        server_id: Option<&str>,
    ) -> Result<Value, ConfigError> {
        let clean_url = normalize_url(url)?;
        let clean_auth = validate_auth(auth)?;
        self.with_data(|data| {
            let comparable = comparable_url(&clean_url);
            let server_id_owned = server_id.map(|id| id.to_string());
            let existing_index = {
                let servers = data.get_mut("servers").and_then(Value::as_array_mut);
                let mut found = None;
                if let Some(items) = servers {
                    for (index, server) in items.iter().enumerate() {
                        let stored =
                            comparable_url(server.get("url").and_then(Value::as_str).unwrap_or(""));
                        let id_match = server_id_owned.is_some()
                            && server.get("id").and_then(Value::as_str)
                                == server_id_owned.as_deref();
                        let url_match = !stored.is_empty() && stored == comparable;
                        if id_match || url_match {
                            found = Some(index);
                            break;
                        }
                    }
                    if found.is_none() {
                        let mut entry = Map::new();
                        entry.insert(
                            "id".to_string(),
                            Value::String(server_id_owned.clone().unwrap_or_else(|| {
                                // 12 hex characters, like uuid4().hex[:12].
                                uuid::Uuid::new_v4().simple().to_string()[..12].to_string()
                            })),
                        );
                        items.push(Value::Object(entry));
                        found = Some(items.len() - 1);
                    }
                }
                found
            };
            let Some(index) = existing_index else {
                return Err(ConfigError("Could not store server profile.".to_string()));
            };
            let servers = data
                .get_mut("servers")
                .and_then(Value::as_array_mut)
                .ok_or_else(|| ConfigError("Could not store server profile.".to_string()))?;
            let Some(server) = servers.get_mut(index).and_then(Value::as_object_mut) else {
                return Err(ConfigError("Could not store server profile.".to_string()));
            };
            server.insert("url".to_string(), Value::String(clean_url.clone()));
            server.insert("auth".to_string(), clean_auth);
            let chosen_name = {
                let given = name.trim();
                let existing = server
                    .get("name")
                    .and_then(Value::as_str)
                    .unwrap_or("")
                    .trim();
                if !given.is_empty() {
                    given.to_string()
                } else if !existing.is_empty() {
                    existing.to_string()
                } else {
                    pretty_host(&clean_url)
                }
            };
            server.insert(
                "name".to_string(),
                Value::String(chosen_name.trim().to_string()),
            );
            server
                .entry("added_at".to_string())
                .or_insert_with(|| Value::String(now_utc_iso()));
            let id = server
                .get("id")
                .and_then(Value::as_str)
                .unwrap_or("")
                .to_string();
            let copy = Value::Object(server.clone());
            let no_active = data
                .get("active_server")
                .map(truthy)
                .map(|active| !active)
                .unwrap_or(true);
            if make_active || no_active {
                data.as_object_mut()
                    .unwrap()
                    .insert("active_server".to_string(), Value::String(id));
            }
            Ok(copy)
        })
    }

    pub fn update_server(&self, server_id: &str, patch: &Value) -> Result<Value, ConfigError> {
        let patch_map = patch
            .as_object()
            .ok_or_else(|| ConfigError("A server patch must be an object.".to_string()))?;
        self.with_data(|data| {
            let Some(index) = Self::find_server_index(data, server_id) else {
                return Err(ConfigError("No such server profile.".to_string()));
            };
            let servers = data
                .get_mut("servers")
                .and_then(Value::as_array_mut)
                .expect("servers array");
            let server = servers[index].as_object_mut().expect("server object");
            if let Some(url) = patch_map.get("url") {
                if !url.is_null() {
                    server.insert(
                        "url".to_string(),
                        Value::String(normalize_url(&py_string(url))?),
                    );
                }
            }
            if let Some(name) = patch_map.get("name") {
                if !name.is_null() {
                    let trimmed = py_string(name).trim().to_string();
                    let value = if trimmed.is_empty() {
                        pretty_host(server.get("url").and_then(Value::as_str).unwrap_or(""))
                    } else {
                        trimmed
                    };
                    server.insert("name".to_string(), Value::String(value));
                }
            }
            if let Some(auth) = patch_map.get("auth") {
                if !auth.is_null() {
                    // `validate_auth` borrows while we hold the map; clone first.
                    let validated = validate_auth(Some(auth))?;
                    server.insert("auth".to_string(), validated);
                }
            }
            if let Some(tls_verify) = patch_map.get("tls_verify") {
                server.insert("tls_verify".to_string(), Value::Bool(truthy(tls_verify)));
            }
            Ok(Value::Object(server.clone()))
        })
    }

    pub fn remove_server(&self, server_id: &str) -> Result<(), ConfigError> {
        self.with_data(|data| {
            let Some(root) = data.as_object_mut() else {
                return Ok(());
            };
            let mut servers: Vec<Value> = root
                .get("servers")
                .and_then(Value::as_array)
                .cloned()
                .unwrap_or_default()
                .into_iter()
                .filter(|server| server.get("id").and_then(Value::as_str) != Some(server_id))
                .collect();
            let active = root
                .get("active_server")
                .and_then(Value::as_str)
                .unwrap_or("")
                .to_string();
            if active == server_id {
                let next = servers
                    .first()
                    .and_then(|server| server.get("id"))
                    .and_then(Value::as_str)
                    .unwrap_or("")
                    .to_string();
                root.insert("active_server".to_string(), Value::String(next));
            }
            root.insert(
                "servers".to_string(),
                Value::Array(std::mem::take(&mut servers)),
            );
            Ok(())
        })
    }

    fn with_accounts(
        &self,
        server_id: &str,
        change: impl FnOnce(&mut Map<String, Value>, &mut Vec<Value>) -> Result<(), ConfigError>,
    ) -> Result<(), ConfigError> {
        self.with_data(|data| {
            let index = Self::find_server_index(data, server_id);
            let server = index.and_then(|index| data["servers"][index].as_object_mut());
            let server =
                server.ok_or_else(|| ConfigError("No such server profile.".to_string()))?;
            let mut rows = match server.get("accounts") {
                Some(Value::Array(rows)) => rows.clone(),
                _ => Vec::new(),
            };
            change(server, &mut rows)?;
            server.insert("accounts".to_string(), Value::Array(rows));
            Ok(())
        })
    }

    /// Keep an account's sign-in and use it.  The first one kept has the
    /// folders that were there before; every other gets its own.
    pub fn put_account(
        &self,
        server_id: &str,
        user: i64,
        name: &str,
        auth: &Value,
    ) -> Result<(), ConfigError> {
        let auth = validate_auth(Some(auth))?;
        self.with_accounts(server_id, |server, rows| {
            let row = match rows.iter().position(|row| row["id"] == user) {
                Some(at) => &mut rows[at],
                None => {
                    let own = !rows.is_empty() || server.contains_key("first_account");
                    if !own {
                        server.insert("first_account".to_string(), json!(user));
                    }
                    // The first one, back after it was signed out.
                    let own = own && server["first_account"] != user;
                    rows.push(json!({"id": user, "own": own}));
                    rows.last_mut().expect("a row was added")
                }
            };
            row["name"] = json!(name);
            row["auth"] = auth.clone();
            server.insert("account".to_string(), json!(user));
            server.insert("auth".to_string(), auth);
            Ok(())
        })
    }

    pub fn use_account(&self, server_id: &str, user: i64) -> Result<(), ConfigError> {
        self.with_accounts(server_id, |server, rows| {
            let row = rows.iter().find(|row| row["id"] == user);
            let row = row.ok_or_else(|| ConfigError("No such account.".to_string()))?;
            server.insert("auth".to_string(), row["auth"].clone());
            server.insert("account".to_string(), json!(user));
            Ok(())
        })
    }

    pub fn remove_account(&self, server_id: &str, user: i64) -> Result<(), ConfigError> {
        self.with_accounts(server_id, |server, rows| {
            if server.get("account") == Some(&json!(user)) {
                let message = "Switch to another account before you remove this one.";
                return Err(ConfigError(message.to_string()));
            }
            rows.retain(|row| row["id"] != user);
            Ok(())
        })
    }

    pub fn activate_server(&self, server_id: &str) -> Result<Value, ConfigError> {
        self.with_data(|data| {
            let Some(index) = Self::find_server_index(data, server_id) else {
                return Err(ConfigError("No such server profile.".to_string()));
            };
            let server = data["servers"][index].clone();
            data.as_object_mut().unwrap().insert(
                "active_server".to_string(),
                Value::String(server_id.to_string()),
            );
            Ok(server)
        })
    }

    /// Merge and sanitise the known config sections, like `ConfigStore.update`.
    pub fn update(&self, patch: &Value) -> Result<Value, ConfigError> {
        self.with_data(|data| {
            let Some(patch_map) = patch.as_object() else {
                return Ok(());
            };
            for key in CONFIG_SECTIONS {
                let Some(value) = patch_map.get(key) else {
                    continue;
                };
                if !value.is_object() {
                    continue;
                }
                let sanitised = sanitize(key, value);
                let merged = match data.get(key) {
                    Some(existing) => merge(existing, &sanitised),
                    None => sanitised,
                };
                data.as_object_mut()
                    .unwrap()
                    .insert(key.to_string(), merged);
            }
            Ok(())
        })?;
        Ok(self.get())
    }

    /// Store what `decide` makes of the matches kept by game number alone;
    /// nothing when it has nothing to say.
    pub fn settle_save_matches(
        &self,
        decide: impl FnOnce(&Value) -> Option<Value>,
    ) -> Result<(), ConfigError> {
        self.with_data(|data| {
            if let Some(matches) = decide(data) {
                data["save_sync"]["by_server"] = matches;
            }
            Ok(())
        })
    }

    /// The saves of one game under `save_sync.by_server.<table>`, the same for
    /// every id its server goes by; an empty list forgets them.
    pub fn set_save_matches(
        &self,
        table_name: &str,
        servers: &[String],
        rom_id: i64,
        ids: &[String],
    ) -> Result<(), ConfigError> {
        self.with_data(|data| {
            let root = data.as_object_mut().unwrap();
            let section = root
                .entry("save_sync".to_string())
                .or_insert_with(|| json!({}));
            let section_map = section.as_object_mut().unwrap();
            let kept = section_map
                .entry("by_server".to_string())
                .or_insert_with(|| json!({}));
            let mut table = kept[table_name].as_object().cloned().unwrap_or_default();
            let values: Vec<String> = ids
                .iter()
                .map(|item| item.trim().to_string())
                .filter(|item| !item.is_empty())
                .collect();
            for server in servers {
                let key = format!("{server}:{rom_id}");
                if values.is_empty() {
                    table.remove(&key);
                } else {
                    table.insert(key, json!(values));
                }
            }
            kept[table_name] = Value::Object(table);
            Ok(())
        })
    }

    pub fn set_platform_emulator(
        &self,
        platform: &str,
        emulator: &str,
    ) -> Result<Value, ConfigError> {
        self.set_emulator(
            "platform_emulators",
            platform.trim().to_lowercase(),
            emulator,
        )
    }

    fn game_key(&self, rom: &str) -> String {
        let server = self.active_server().unwrap_or(Value::Null);
        format!("{}:{rom}", server["id"].as_str().unwrap_or(""))
    }

    /// The emulators chosen for single games of the active server, by game.
    /// A game that isn't here plays with its platform's.
    pub fn game_emulators(&self) -> HashMap<i64, String> {
        let config = self.get();
        let Some(table) = config["emulation"]["game_emulators"].as_object() else {
            return HashMap::new();
        };
        let server = self.game_key("");
        table
            .iter()
            .filter_map(|(key, chosen)| {
                let rom = key.strip_prefix(&server)?.parse().ok()?;
                Some((rom, chosen.as_str()?.to_string()))
            })
            .collect()
    }

    pub fn set_game_emulator(&self, rom_id: i64, emulator: &str) -> Result<Value, ConfigError> {
        self.set_emulator(
            "game_emulators",
            self.game_key(&rom_id.to_string()),
            emulator,
        )
    }

    /// Remember an emulator under `emulation.<table>`; an empty one forgets it.
    fn set_emulator(
        &self,
        table_name: &str,
        key: String,
        emulator: &str,
    ) -> Result<Value, ConfigError> {
        self.with_data(|data| {
            let root = data.as_object_mut().unwrap();
            let section = root
                .entry("emulation".to_string())
                .or_insert_with(|| json!({}));
            let section_map = section.as_object_mut().unwrap();
            let mut table = section_map
                .get(table_name)
                .and_then(Value::as_object)
                .cloned()
                .unwrap_or_default();
            let chosen = emulator.trim().to_string();
            if !key.is_empty() {
                if chosen.is_empty() {
                    table.remove(&key);
                } else {
                    table.insert(key, Value::String(chosen));
                }
            }
            section_map.insert(table_name.to_string(), Value::Object(table));
            Ok(())
        })?;
        Ok(self.get())
    }

    pub fn set_kiosk_secret(&self, salt: &str, digest: &str) -> Result<Value, ConfigError> {
        self.with_data(|data| {
            let root = data.as_object_mut().unwrap();
            let section = root.entry("lock".to_string()).or_insert_with(|| json!({}));
            let map = section.as_object_mut().unwrap();
            map.insert("pin_salt".to_string(), Value::String(salt.to_string()));
            map.insert("pin_hash".to_string(), Value::String(digest.to_string()));
            map.insert("pin_set_at".to_string(), Value::String(now_utc_iso()));
            map.insert("failed_attempts".to_string(), json!(0));
            map.insert("locked_until".to_string(), json!(0));
            Ok(())
        })?;
        Ok(self.get())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    fn scratch_dir(name: &str) -> PathBuf {
        let dir =
            std::env::temp_dir().join(format!("rommarcade-core-{}-{}", name, std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn only_a_steam_deck_leaves_start_to_the_game() {
        assert!(is_steam_deck("Jupiter\n"));
        assert!(is_steam_deck("Galileo\n"));
        assert!(!is_steam_deck("Standard PC"));
        assert!(!is_steam_deck(""));

        let after = |version: i64, cabinet: bool| {
            let saved = json!({"version": version, "controller": {"start_exits_game": true}});
            let mut root = saved.as_object().unwrap().clone();
            hand_over_start(&mut root, cabinet);
            root["controller"]["start_exits_game"].clone()
        };
        assert_eq!(after(2, false), false);
        assert_eq!(after(2, true), true);
        assert_eq!(after(3, false), true); // chosen since
    }

    #[test]
    fn default_config_is_this_version_with_every_section() {
        let config = default_config();
        assert_eq!(config["version"], json!(CONFIG_VERSION));
        for section in CONFIG_SECTIONS {
            assert!(config.get(section).is_some(), "missing section {section}");
        }
        assert_eq!(config["web"]["port"], json!(8790));
        assert_eq!(config["lock"]["unlock_minutes"], json!(10));
        assert_eq!(config["controller"]["profile"], json!("auto"));
        assert_eq!(config["setup"]["machine"], json!(""));
        assert_eq!(config["ui"]["start_big_picture"], json!(false));
    }

    #[test]
    fn the_machine_choice_and_the_start_setting_are_saved_and_cleaned() {
        let dir = scratch_dir("machine");
        let store = ConfigStore::new(Some(dir.join("config.json")));
        store
            .update(&json!({"setup": {"machine": "Arcade"}, "ui": {"start_big_picture": 1}}))
            .unwrap();
        assert_eq!(store.get()["setup"]["machine"], json!("arcade"));
        assert_eq!(store.get()["ui"]["start_big_picture"], json!(true));
        assert_eq!(store.get()["ui"]["theme"], json!("arcade"));
        for (sent, kept) in [("night-2", "night-2"), ("../x", ""), ("", "")] {
            for name in ["app_theme", "big_picture_theme"] {
                store.update(&json!({"ui": {name: sent}})).unwrap();
                assert_eq!(store.get()["ui"][name], json!(kept));
            }
        }
        assert_eq!(store.get()["ui"]["start_big_picture"], json!(true));
        assert_eq!(store.get()["ui"]["big_picture_videos"], json!(true));
        store
            .update(&json!({"ui": {"big_picture_videos": 0, "big_picture_video_sound": 1}}))
            .unwrap();
        assert_eq!(store.get()["ui"]["big_picture_videos"], json!(false));
        assert_eq!(store.get()["ui"]["big_picture_video_sound"], json!(true));
        let saver = |store: &ConfigStore| {
            let ui = store.get()["ui"].clone();
            (
                ui["big_picture_screensaver"].clone(),
                ui["big_picture_screensaver_minutes"].clone(),
            )
        };
        assert_eq!(saver(&store), (json!("art"), json!(5)));
        for (sent, kept) in [
            (json!(["Videos", 0]), (json!("videos"), json!(1))),
            (json!(["off", "15"]), (json!("off"), json!(15))),
            (json!(["pipes", 9999]), (json!("art"), json!(240))),
            (json!([null, "soon"]), (json!("art"), json!(240))),
        ] {
            store
                .update(&json!({"ui": {
                    "big_picture_screensaver": sent[0],
                    "big_picture_screensaver_minutes": sent[1],
                }}))
                .unwrap();
            assert_eq!(saver(&store), kept);
        }
        // Not a server yet: setup comes first.
        assert!(!store.start_big_picture());
        store
            .add_server("http://romm.local", None, "Home", true, None)
            .unwrap();
        assert!(store.start_big_picture());
        assert!(!store.needs_setup() && !store.has_lock_pin());
        store
            .update(&json!({"setup": {"finished": false}}))
            .unwrap();
        // Closed half way: the server is there, and the choice made before it.
        assert!(store.needs_setup());
        assert_eq!(store.get()["setup"]["machine"], json!("arcade"));
        store
            .update(&json!({"setup": {"machine": "toaster", "finished": true}}))
            .unwrap();
        assert_eq!(store.get()["setup"]["machine"], json!(""));
        store
            .update(&json!({"ui": {"start_big_picture": false}}))
            .unwrap();
        assert!(!store.start_big_picture());
    }

    #[test]
    fn a_server_that_cannot_be_read_is_listed_with_its_reason_and_can_be_removed() {
        let dir = scratch_dir("bad-server");
        let path = dir.join("config.json");
        let stored = json!({
            "active_server": "bad",
            "servers": [
                {"id": "bad", "url": "http://romm..local:7676", "auth": {"mode": "token", "token": "rmm_secret"}},
                {"id": "good", "url": "http://romm.local", "auth": {"mode": "none"}},
                {"url": 7},
                "ftp://nas",
            ],
        });
        fs::write(&path, stored.to_string()).unwrap();
        let store = ConfigStore::new(Some(path));
        let listed = store.masked()["servers"].clone();
        assert_eq!(listed[0]["url"], json!("http://romm..local:7676"));
        assert_eq!(
            listed[0]["problem"],
            json!("The server URL has an empty part in its host name.")
        );
        assert!(!listed.to_string().contains("rmm_secret"));
        assert!(listed[1].get("problem").is_none());
        assert_eq!(listed[2]["id"], json!("server-3"));
        assert_eq!(listed[3]["url"], json!("ftp://nas"));
        assert!(listed[3]["problem"].is_string());
        // Reading it changes nothing on disk, and the reason is never stored.
        for id in ["bad", "server-3", "server-4"] {
            store.remove_server(id).unwrap();
        }
        let left = store.get();
        assert_eq!(left["servers"].as_array().unwrap().len(), 1);
        assert_eq!(left["active_server"], json!("good"));
        assert!(!left.to_string().contains("problem"));
    }

    #[test]
    fn normalize_url_handles_the_ways_people_paste_a_server() {
        assert_eq!(
            normalize_url("192.168.86.30:7676").unwrap(),
            "http://192.168.86.30:7676"
        );
        assert_eq!(normalize_url("romm.local").unwrap(), "http://romm.local");
        assert_eq!(
            normalize_url("romm.local:7676").unwrap(),
            "https://romm.local:7676",
            "a port means the Python local-host rule does not match (.local suffix check is literal)"
        );
        assert_eq!(
            normalize_url("romm.example.com").unwrap(),
            "https://romm.example.com"
        );
        assert_eq!(
            normalize_url("https://romm.example.com/romm/api/").unwrap(),
            "https://romm.example.com/romm"
        );
        assert_eq!(
            normalize_url("  http://localhost:8080/  ").unwrap(),
            "http://localhost:8080"
        );
        assert!(normalize_url("").is_err());
        assert_eq!(
            normalize_url("ftp://romm.example.com").unwrap_err().0,
            "The server URL must start with http:// or https://."
        );
        assert_eq!(
            normalize_url("http://romm.example.com/a b").unwrap_err().0,
            "The server URL can't contain spaces. Replace each space with %20."
        );
        assert_eq!(
            normalize_url("http://romm..local:7676").unwrap_err().0,
            "The server URL has an empty part in its host name."
        );
        assert_eq!(
            normalize_url("http://romm.example.com:notaport")
                .unwrap_err()
                .0,
            "The server URL is not a valid web address."
        );
    }

    #[test]
    fn validate_auth_maps_every_mode_and_refuses_missing_secrets() {
        assert_eq!(validate_auth(None).unwrap(), json!({"mode": "none"}));
        assert_eq!(
            validate_auth(Some(&json!({"mode": "bearer", "token": " rmm_abc "}))).unwrap(),
            json!({"mode": "token", "token": "rmm_abc"})
        );
        assert_eq!(
            validate_auth(Some(
                &json!({"mode": "basic", "username": "james", "password": "pw"})
            ))
            .unwrap(),
            json!({"mode": "password", "username": "james", "password": "pw"})
        );
        assert_eq!(
            validate_auth(Some(&json!({"mode": "token", "token": "  "})))
                .unwrap_err()
                .0,
            "A client token is required."
        );
        assert_eq!(
            validate_auth(Some(&json!({"mode": "password", "username": "james"})))
                .unwrap_err()
                .0,
            "A password is required."
        );
        assert_eq!(
            validate_auth(Some(&json!({"mode": "magic"})))
                .unwrap_err()
                .0,
            "Unsupported authentication mode: magic"
        );
        assert_eq!(
            validate_auth(Some(&json!("token"))).unwrap_err().0,
            "Authentication must be an object."
        );
    }

    #[test]
    fn auth_headers_match_the_python_client() {
        assert_eq!(
            auth_headers(&json!({"mode": "token", "token": "rmm_x"})),
            vec![("Authorization".to_string(), "Bearer rmm_x".to_string())]
        );
        assert_eq!(
            auth_headers(&json!({"mode": "password", "username": "james", "password": "pw"})),
            vec![(
                "Authorization".to_string(),
                "Basic amFtZXM6cHc=".to_string()
            )]
        );
        assert!(auth_headers(&json!({"mode": "none"})).is_empty());
    }

    #[test]
    fn mask_secret_matches_the_python_mask_length() {
        assert_eq!(mask_secret(""), "");
        assert_eq!(mask_secret("abc"), "••••");
        assert_eq!(mask_secret("a".repeat(36).as_str()), "•".repeat(12));
    }

    #[test]
    fn a_real_0_20_x_config_is_imported_and_migrated() {
        let dir = scratch_dir("import");
        let path = dir.join("config.json");
        let v1 = json!({
            "version": 1,
            "active_server": "abc123",
            "servers": [{
                "id": "abc123",
                "url": "http://192.168.86.30:7676",
                "name": "NAS",
                "auth": {"mode": "token", "token": "rmm_secret"},
                "added_at": "2026-06-01T10:00:00+00:00"
            }],
            "ui": {"theme": "arcade", "sort": "name", "view": "grid"},
            "kiosk": {
                "enabled": true,
                "pin_salt": "salt",
                "pin_hash": "hash",
                "pin_set_at": "2026-06-01T10:00:00+00:00",
                "failed_attempts": 0,
                "locked_until": 0,
                "unlock_minutes": 5,
                "idle_seconds": 90,
                "platforms": ["nes", "snes"]
            },
            "emudeck": {"enabled": true, "root": "/home/james/Emulation"},
            "emulation": {"provider": "emudeck", "fallback_to_emudeck": true, "enabled": true}
        });
        fs::write(&path, serde_json::to_string_pretty(&v1).unwrap()).unwrap();
        let store = ConfigStore::new(Some(path.clone()));
        let config = store.get();
        assert_eq!(config["version"], json!(CONFIG_VERSION));
        assert!(config.get("emudeck").is_none(), "dead section removed");
        assert!(config["emulation"].get("provider").is_none());
        assert_eq!(config["lock"]["enabled"], json!(true));
        assert_eq!(config["lock"]["platforms"], json!(["nes", "snes"]));
        assert_eq!(config["lock"]["unlock_minutes"], json!(5));
        assert_eq!(config["ui"]["last_seen_version"], json!("0.20.5"));
        assert_eq!(config["servers"][0]["auth"]["token"], json!("rmm_secret"));
        assert!(
            config.get("kiosk").is_none(),
            "kiosk folded into lock on read"
        );
    }

    #[test]
    fn masked_config_hides_secrets_and_pin_without_inventing_them() {
        let dir = scratch_dir("masked");
        let store = ConfigStore::new(Some(dir.join("config.json")));
        let server = store
            .add_server(
                "http://192.168.86.30:7676",
                Some(&json!({"mode": "token", "token": "rmm_0123456789"})),
                "NAS",
                true,
                None,
            )
            .unwrap();
        store
            .update(&json!({"lock": {"enabled": true, "platforms": ["NES", "snes", "bad slug"]}}))
            .unwrap();
        let masked = store.masked();
        assert_eq!(masked["servers"][0]["auth"]["token"], json!("••••"));
        assert_eq!(masked["servers"][0]["auth"]["has_secret"], json!(true));
        assert_eq!(masked["lock"]["platforms"], json!(["nes", "snes"]));
        assert_eq!(masked["kiosk"], masked["lock"]);
        assert_eq!(masked["lock"]["has_pin"], json!(false));
        assert!(masked["lock"].get("pin_hash").is_none());
        assert_eq!(server["name"], json!("NAS"));
    }

    #[test]
    fn saving_writes_atomic_file_with_mode_600() {
        let dir = scratch_dir("save");
        let path = dir.join("config.json");
        let store = ConfigStore::new(Some(path.clone()));
        store.update(&json!({"ui": {"theme": "midnight"}})).unwrap();
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mode = fs::metadata(&path).unwrap().permissions().mode() & 0o777;
            assert_eq!(mode, 0o600);
        }
        assert!(!dir.join("config.json.tmp").exists());
        let raw: Value = serde_json::from_str(&fs::read_to_string(&path).unwrap()).unwrap();
        assert_eq!(raw["ui"]["theme"], json!("midnight"));
        assert!(raw.get("kiosk").is_some(), "downgrade mirror is written");
    }

    #[test]
    fn config_writes_from_python_are_seen_by_the_next_rust_read() {
        // Second process simulation: a raw write on disk is picked up by get().
        let dir = scratch_dir("external");
        let path = dir.join("config.json");
        let store = ConfigStore::new(Some(path.clone()));
        assert_eq!(store.get()["ui"]["theme"], json!("arcade"));
        let mut written = default_config();
        written["ui"]["theme"] = json!("crt");
        fs::write(&path, serde_json::to_string_pretty(&written).unwrap()).unwrap();
        assert_eq!(store.get()["ui"]["theme"], json!("crt"));
    }

    #[test]
    fn corrupt_config_keeps_a_broken_copy_and_defaults() {
        let dir = scratch_dir("corrupt");
        let path = dir.join("config.json");
        fs::write(&path, "{not json").unwrap();
        let store = ConfigStore::new(Some(path.clone()));
        let config = store.get();
        assert_eq!(config["version"], json!(CONFIG_VERSION));
        assert!(dir.join("config.json.broken").exists());
    }

    #[test]
    fn adding_the_same_url_updates_the_existing_profile() {
        let dir = scratch_dir("servers");
        let store = ConfigStore::new(Some(dir.join("config.json")));
        let first = store
            .add_server(
                "192.168.86.30:7676",
                Some(&json!({"mode": "token", "token": "rmm_one"})),
                "NAS",
                true,
                None,
            )
            .unwrap();
        let second = store
            .add_server(
                "http://192.168.86.30:7676/api/",
                Some(&json!({"mode": "token", "token": "rmm_two"})),
                "",
                true,
                None,
            )
            .unwrap();
        assert_eq!(first["id"], second["id"]);
        assert_eq!(second["name"], json!("NAS"));
        assert_eq!(store.get()["servers"].as_array().unwrap().len(), 1);
        assert_eq!(store.get()["servers"][0]["auth"]["token"], json!("rmm_two"));
    }

    #[test]
    fn removing_the_active_server_falls_back_to_the_next_profile() {
        let dir = scratch_dir("remove");
        let store = ConfigStore::new(Some(dir.join("config.json")));
        let one = store
            .add_server("http://one.local:7676", None, "One", true, None)
            .unwrap();
        let two = store
            .add_server("http://two.local:7676", None, "Two", true, None)
            .unwrap();
        assert_eq!(store.get()["active_server"], two["id"]);
        store.remove_server(two["id"].as_str().unwrap()).unwrap();
        assert_eq!(store.get()["active_server"], one["id"]);
    }

    #[test]
    fn sanitize_drops_pin_fields_from_any_section() {
        let cleaned = sanitize(
            "lock",
            &json!({"enabled": true, "pin_hash": "h", "pin_salt": "s", "unlock_minutes": 999}),
        );
        assert!(cleaned.get("pin_hash").is_none());
        assert!(cleaned.get("pin_salt").is_none());
        assert_eq!(cleaned["unlock_minutes"], json!(240));
        let other = sanitize("ui", &json!({"theme": "arcade", "pin_hash": "h"}));
        assert!(other.get("pin_hash").is_none());
    }

    #[test]
    fn save_bindings_can_be_removed_by_an_empty_list() {
        let dir = scratch_dir("bindings");
        let store = ConfigStore::new(Some(dir.join("config.json")));
        let servers = ["s".to_string()];
        let set = |ids: &[String]| store.set_save_matches("bindings", &servers, 7, ids);
        let kept = || store.get()["save_sync"]["by_server"]["bindings"].clone();
        set(&["a".to_string(), "b".to_string()]).unwrap();
        assert_eq!(kept(), json!({"s:7": ["a", "b"]}));
        set(&[]).unwrap();
        assert_eq!(kept(), json!({}));
    }

    #[test]
    fn a_games_emulator_is_kept_by_server_and_survives_a_settings_save() {
        let dir = scratch_dir("game-emulator");
        let store = ConfigStore::new(Some(dir.join("config.json")));
        store.set_game_emulator(7, "ares").unwrap();
        store
            .update(&json!({"emulation": {"enabled": true}}))
            .unwrap();
        assert_eq!(store.game_emulators(), HashMap::from([(7, "ares".into())]));
        store
            .update(&json!({"emulation": {"game_emulators": {"other:7": "mesen", "x": "ares"}}}))
            .unwrap();
        assert_eq!(store.game_emulators().get(&7).unwrap(), "ares");
        assert!(store.get()["emulation"]["game_emulators"]
            .get("x")
            .is_none());
        store.set_game_emulator(7, "").unwrap();
        assert!(store.game_emulators().is_empty());
    }

    #[test]
    fn platform_emulator_empty_choice_deletes_the_key() {
        let dir = scratch_dir("emulator");
        let store = ConfigStore::new(Some(dir.join("config.json")));
        store.set_platform_emulator("PSX", "retroarch").unwrap();
        assert_eq!(
            store.get()["emulation"]["platform_emulators"]["psx"],
            json!("retroarch")
        );
        store.set_platform_emulator("psx", "").unwrap();
        assert!(store.get()["emulation"]["platform_emulators"]
            .get("psx")
            .is_none());
    }

    #[test]
    fn window_geometry_round_trips_and_keeps_other_window_keys() {
        let dir = scratch_dir("window-geometry");
        let path = dir.join("config.json");
        let store = ConfigStore::new(Some(path.clone()));
        // A UI save wrote frameless first; geometry must not clear it.
        store
            .update(&json!({"web": {"window": {"frameless": true}}}))
            .unwrap();
        store
            .set_window_geometry(Some(120.4), Some(90.6), Some(1088.0), Some(640.0), false)
            .unwrap();
        let stored = store.window_geometry();
        assert_eq!(
            stored,
            json!({"x": 120, "y": 91, "width": 1088, "height": 640, "maximized": false, "frameless": true})
        );
        // Maximised: only the bit changes, the restored rect stays.
        store
            .set_window_geometry(None, None, None, None, true)
            .unwrap();
        let stored = store.window_geometry();
        assert_eq!(
            stored,
            json!({"x": 120, "y": 91, "width": 1088, "height": 640, "maximized": true, "frameless": true})
        );
        // Wayland: no position, size only.
        store
            .set_window_geometry(None, None, Some(900.0), Some(620.0), false)
            .unwrap();
        let stored = store.window_geometry();
        assert_eq!(
            stored,
            json!({"x": 120, "y": 91, "width": 900, "height": 620, "maximized": false, "frameless": true})
        );
        // It is on disk, not only in memory: a fresh store reads it back.
        let reread = ConfigStore::new(Some(path));
        assert_eq!(reread.window_geometry()["width"], json!(900));
        assert_eq!(reread.window_geometry()["x"], json!(120));
    }

    #[test]
    fn window_geometry_is_empty_before_anything_is_saved() {
        let dir = scratch_dir("window-geometry-empty");
        let store = ConfigStore::new(Some(dir.join("config.json")));
        assert_eq!(store.window_geometry(), json!({}));
    }
}
