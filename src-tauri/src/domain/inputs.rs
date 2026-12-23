//! Azahar's pad profile (`rommarcade/inputs.py`, the parts `/api/emulation/input`
//! uses).  SDL (via `controllers::sdl_pads`) supplies the GUID Azahar binds
//! against; the profile is edited line by line in `qt-config.ini` so every other
//! key and profile is copied through untouched.

use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

use serde_json::{json, Map, Value};

use crate::domain::controllers::sdl_pads;
use crate::domain::pad_bindings::{raw_buttons, Raw};

pub const PROFILE_NAME: &str = "RomMArcade Pad";

/// Azahar's buttons, SDL's names for the ones they are on, and an Xbox pad's
/// numbers for a pad SDL has no layout for.
const PAD_BINDINGS: &[(&str, &str, &str)] = &[
    ("button_a", "b", "button:1"),
    ("button_b", "a", "button:0"),
    ("button_x", "y", "button:3"),
    ("button_y", "x", "button:2"),
    ("button_zl", "leftshoulder", "button:4"),
    ("button_zr", "rightshoulder", "button:5"),
    ("button_select", "back", "button:6"),
    ("button_start", "start", "button:7"),
    ("button_up", "dpup", "hat:0,direction:up"),
    ("button_down", "dpdown", "hat:0,direction:down"),
    ("button_left", "dpleft", "hat:0,direction:left"),
    ("button_right", "dpright", "hat:0,direction:right"),
    (
        "button_l",
        "lefttrigger",
        "axis:2,threshold:0.5,direction:+",
    ),
    (
        "button_r",
        "righttrigger",
        "axis:5,threshold:0.5,direction:+",
    ),
    (
        "circle_pad",
        "leftx,lefty",
        "axis_x:0,axis_y:1,deadzone:0.100000",
    ),
    (
        "c_stick",
        "rightx,righty",
        "axis_x:3,axis_y:4,deadzone:0.100000",
    ),
];

/// Where a pad has the buttons `sdl` names, in Azahar's words.
fn pad_base(mapping: &str, sdl: &str) -> Option<String> {
    let raw = raw_buttons(mapping);
    if let Some((x, y)) = sdl.split_once(',') {
        let (Raw::Axis(x), Raw::Axis(y)) = (*raw.get(x)?, *raw.get(y)?) else {
            return None;
        };
        return Some(format!("axis_x:{x},axis_y:{y},deadzone:0.100000"));
    }
    Some(match *raw.get(sdl)? {
        Raw::Button(number) => format!("button:{number}"),
        Raw::Axis(number) => format!("axis:{number},threshold:0.5,direction:+"),
        Raw::Hat(hat, direction) => {
            let name = match direction {
                1 => "up",
                2 => "right",
                4 => "down",
                _ => "left",
            };
            format!("hat:{hat},direction:{name}")
        }
    })
}

const PROFILE_EXTRAS: &[(&str, &str)] = &[
    ("motion_device", "engine:cemuhookudp"),
    ("touch_device", "engine:emu_window"),
    ("use_touchpad", "false"),
    ("use_touch_from_button", "false"),
    ("controller_touch_device", ""),
    ("touch_from_button_map", "0"),
    ("udp_input_address", "127.0.0.1"),
    ("udp_input_port", "26760"),
    ("udp_pad_index", "0"),
];

const KEYBOARD_EXTRAS: &[(&str, &str)] = &[
    ("button_home", "code:66,engine:keyboard"),
    ("button_power", "code:86,engine:keyboard"),
    ("button_debug", "code:79,engine:keyboard"),
    ("button_gpio14", "code:80,engine:keyboard"),
];

struct Config {
    lines: Vec<String>,
    keys: Vec<(String, String)>,
    raw: Vec<(String, String)>,
}

fn home_dir() -> PathBuf {
    if let Ok(home) = std::env::var("HOME") {
        if !home.is_empty() {
            return PathBuf::from(home);
        }
    }
    if let Ok(profile) = std::env::var("USERPROFILE") {
        if !profile.is_empty() {
            return PathBuf::from(profile);
        }
    }
    PathBuf::from(".")
}

/// Where Azahar keeps `qt-config.ini`, flatpak first when both exist.
pub fn azahar_config_path(home: Option<&Path>) -> PathBuf {
    let base = home.map(Path::to_path_buf).unwrap_or_else(home_dir);
    let native = base
        .join(".config")
        .join("azahar-emu")
        .join("qt-config.ini");
    let flatpak = base
        .join(".var")
        .join("app")
        .join("org.azahar_emu.Azahar")
        .join("config")
        .join("azahar-emu")
        .join("qt-config.ini");
    if flatpak.is_file() {
        return flatpak;
    }
    native
}

/// The settings of the Azahar about to run.  It writes them when it closes, so
/// before its first start there is an empty one for the pad's profile.
fn azahar_file(home: &Path, sandboxed: bool) -> Option<PathBuf> {
    if !cfg!(target_os = "linux") {
        return None;
    }
    let folder = match sandboxed {
        true => ".var/app/org.azahar_emu.Azahar/config",
        false => ".config",
    };
    let file = home.join(folder).join("azahar-emu/qt-config.ini");
    if !file.exists() {
        fs::create_dir_all(file.parent()?).ok()?;
        fs::write(&file, "[Controls]\n").ok()?;
    }
    Some(file)
}

/// Every joystick SDL can see, with the GUID Azahar binds against.
pub fn pads() -> Vec<Value> {
    sdl_pads()
}

fn split_value(raw: &str) -> String {
    let text = raw.trim();
    let bytes = text.as_bytes();
    if bytes.len() >= 2 && bytes[0] == b'"' && bytes[bytes.len() - 1] == b'"' {
        text[1..text.len() - 1].to_string()
    } else {
        text.to_string()
    }
}

fn quote(value: &str) -> String {
    format!("\"{}\"", value.replace('"', "\\\""))
}

fn section_bounds(lines: &[String], title: &str) -> Option<(usize, usize)> {
    let marker = format!("[{title}]");
    let start = lines.iter().position(|line| line.trim() == marker)?;
    let mut end = lines.len();
    for (index, line) in lines.iter().enumerate().skip(start + 1) {
        if line.trim_start().starts_with('[') {
            end = index;
            break;
        }
    }
    Some((start, end))
}

fn kv_get(entries: &[(String, String)], key: &str) -> String {
    entries
        .iter()
        .find(|(name, _)| name == key)
        .map(|(_, value)| value.clone())
        .unwrap_or_default()
}

fn kv_set(entries: &mut Vec<(String, String)>, key: &str, value: String) {
    if let Some(found) = entries.iter_mut().find(|(name, _)| name == key) {
        found.1 = value;
    } else {
        entries.push((key.to_string(), value));
    }
}

fn kv_setdefault(entries: &mut Vec<(String, String)>, key: &str, value: String) {
    if !entries.iter().any(|(name, _)| name == key) {
        entries.push((key.to_string(), value));
    }
}

fn read_config(path: &Path) -> Config {
    let text = if path.is_file() {
        fs::read_to_string(path).unwrap_or_default()
    } else {
        String::new()
    };
    let lines: Vec<String> = text.lines().map(str::to_string).collect();
    let mut keys: Vec<(String, String)> = Vec::new();
    let mut raw: Vec<(String, String)> = Vec::new();
    if let Some((start, end)) = section_bounds(&lines, "Controls") {
        for line in &lines[start + 1..end] {
            let Some((key_part, value_part)) = line.split_once('=') else {
                continue;
            };
            if key_part.trim_start().starts_with('#') {
                continue;
            }
            let name = key_part.trim().to_string();
            kv_set(&mut keys, &name, split_value(value_part));
            kv_set(&mut raw, &name, value_part.trim().to_string());
        }
    }
    Config { lines, keys, raw }
}

fn profile_index_of(key: &str) -> Option<i64> {
    let rest = key.strip_prefix("profiles\\")?;
    let end = rest.find('\\')?;
    let digits = &rest[..end];
    if digits.is_empty() || !digits.chars().all(|c| c.is_ascii_digit()) {
        return None;
    }
    digits.parse::<i64>().ok()
}

fn profile_indexes(keys: &[(String, String)]) -> Vec<i64> {
    let mut found: Vec<i64> = keys
        .iter()
        .filter_map(|(key, _)| profile_index_of(key))
        .collect();
    found.sort_unstable();
    found.dedup();
    found
}

fn profile_field(keys: &[(String, String)], index: i64, field: &str) -> String {
    kv_get(keys, &format!("profiles\\{index}\\{field}"))
}

fn first_guid(value: &str) -> Option<String> {
    let bytes = value.as_bytes();
    let marker = b"guid:";
    let at = value.find("guid:")?;
    let start = at + marker.len();
    let tail = &bytes[start.min(bytes.len())..];
    if tail.len() < 32 || !tail[..32].iter().all(|byte| byte.is_ascii_hexdigit()) {
        return None;
    }
    Some(String::from_utf8_lossy(&tail[..32]).to_lowercase())
}

fn profile_ready(keys: &[(String, String)], index: i64, guid: &str) -> bool {
    for field in ["button_a", "button_b", "button_x", "button_y", "circle_pad"] {
        let value = profile_field(keys, index, field);
        if !value.contains("engine:sdl") {
            return false;
        }
        if !guid.is_empty() {
            match first_guid(&value) {
                Some(bound) if bound == guid.to_lowercase() => {}
                _ => return false,
            }
        }
    }
    true
}

fn binding_value(base: &str, guid: &str) -> String {
    let mut pieces: Vec<&str> = base.split(',').filter(|piece| !piece.is_empty()).collect();
    pieces.push("engine:sdl");
    let joined = pieces.join(",");
    if guid.is_empty() {
        format!("{joined},port:0")
    } else {
        format!("{joined},guid:{guid},port:0")
    }
}

fn py_int(raw: &str) -> Option<i64> {
    let text = raw.trim();
    if text.is_empty() {
        return None;
    }
    text.replace('_', "").parse::<i64>().ok()
}

/// What the config says about the pad, without changing anything.
pub fn azahar_input_status(path: Option<&Path>) -> Value {
    let pads_seen = pads();
    azahar_input_status_with(path, &pads_seen)
}

fn azahar_input_status_with(path: Option<&Path>, pads_seen: &[Value]) -> Value {
    let target = path
        .map(Path::to_path_buf)
        .unwrap_or_else(|| azahar_config_path(None));
    let exists = target.is_file();
    let mut status = json!({
        "config": target.to_string_lossy(),
        "exists": exists,
        "pads": pads_seen,
        "profile": "",
        "profile_index": 0,
        "profiles": [],
        "ready": false,
        "reason": "",
    });
    if !exists {
        status["reason"] =
            json!("Azahar has not written its settings yet; they are created on first launch.");
        return status;
    }
    let config = read_config(&target);
    let indexes = profile_indexes(&config.keys);
    let names: Vec<(i64, String)> = indexes
        .iter()
        .map(|index| {
            let name = profile_field(&config.keys, *index, "name");
            let name = if name.is_empty() {
                format!("Profile {index}")
            } else {
                name
            };
            (*index, name)
        })
        .collect();
    let active = py_int(&kv_get(&config.keys, "profile")).unwrap_or(0);
    let active_number = (active + 1).max(1);
    let profile_name = names
        .iter()
        .find(|(index, _)| *index == active_number)
        .map(|(_, name)| name.clone())
        .unwrap_or_else(|| format!("Profile {active_number}"));
    status["profiles"] = Value::Array(
        names
            .iter()
            .map(|(index, name)| json!({"index": index, "name": name}))
            .collect(),
    );
    status["profile_index"] = json!(active_number);
    status["profile"] = json!(profile_name);
    let primary = pads_seen
        .first()
        .and_then(|pad| pad.get("guid"))
        .and_then(Value::as_str)
        .unwrap_or("");
    let ready = profile_ready(&config.keys, active_number, primary);
    status["ready"] = json!(ready);
    if ready {
        status["reason"] = json!("");
    } else if pads_seen.is_empty() {
        status["reason"] = json!("No controller is connected.");
    } else {
        let pad_name = pads_seen
            .first()
            .and_then(|pad| pad.get("name"))
            .and_then(Value::as_str)
            .unwrap_or("");
        status["reason"] = json!(format!(
            "{profile_name} does not bind {pad_name}. \
             A profile written for a different pad does nothing at all."
        ));
    }
    status
}

fn state_path(data_root: &Path) -> PathBuf {
    data_root.join("input-profiles.json")
}

pub(super) fn read_state(data_root: Option<&Path>) -> Map<String, Value> {
    let Some(root) = data_root else {
        return Map::new();
    };
    let Ok(text) = fs::read_to_string(state_path(root)) else {
        return Map::new();
    };
    match serde_json::from_str::<Value>(&text) {
        Ok(Value::Object(map)) => map,
        _ => Map::new(),
    }
}

pub(super) fn write_state(data_root: &Path, payload: &Map<String, Value>) {
    if let Err(_error) = (|| -> std::io::Result<()> {
        fs::create_dir_all(data_root)?;
        let path = state_path(data_root);
        let temp = path.with_file_name("input-profiles.json.part");
        let text = serde_json::to_string_pretty(&Value::Object(payload.clone()))
            .unwrap_or_else(|_| "{}".to_string());
        fs::write(&temp, text + "\n")?;
        fs::rename(&temp, &path)
    })() {
        // The profile file is the thing that matters; an unwritable state file
        // only means the next launch cannot remember this profile index.
    }
}

fn profile_lines(index: i64, fields: &[(String, String)], raw: &[(String, String)]) -> Vec<String> {
    let mut out = Vec::new();
    for (field, written) in fields {
        let key = format!("profiles\\{index}\\{field}");
        let flag_key = format!("{key}\\default");
        out.push(format!("{key}={written}"));
        let flag = raw
            .iter()
            .find(|(name, _)| *name == flag_key)
            .map(|(_, value)| value.clone())
            .unwrap_or_else(|| "false".to_string());
        out.push(format!("{flag_key}={flag}"));
    }
    out
}

#[allow(clippy::too_many_arguments)]
fn render_controls(
    lines: &[String],
    bounds: (usize, usize),
    raw: &[(String, String)],
    index: i64,
    fields: &[(String, String)],
    active: i64,
    size: i64,
) -> Vec<String> {
    let (start, end) = bounds;
    let mut body: Vec<String> = Vec::new();
    let mut placed = false;
    let mut sized = false;
    let prefix = format!("profiles\\{index}\\");
    for line in &lines[start + 1..end] {
        let key = line
            .split_once('=')
            .map(|(name, _)| name)
            .unwrap_or(line)
            .trim()
            .to_string();
        if key == "profile" {
            body.push(format!("profile={active}"));
            continue;
        }
        if key == "profile\\default" {
            body.push("profile\\default=false".to_string());
            continue;
        }
        if key == "profiles\\size" {
            body.push(format!("profiles\\size={size}"));
            sized = true;
            continue;
        }
        if key.starts_with(&prefix) {
            if !placed {
                body.extend(profile_lines(index, fields, raw));
                placed = true;
            }
            continue;
        }
        body.push(line.clone());
    }
    if !placed {
        body.extend(profile_lines(index, fields, raw));
    }
    if !sized {
        body.insert(0, format!("profiles\\size={size}"));
    }
    let mut out: Vec<String> = lines[..=start].to_vec();
    out.extend(body);
    out.extend_from_slice(&lines[end..]);
    out
}

pub(super) fn utc_iso() -> String {
    let seconds = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|duration| duration.as_secs() as i64)
        .unwrap_or(0);
    let days = seconds.div_euclid(86_400);
    let rem = seconds.rem_euclid(86_400);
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
    format!(
        "{:04}-{:02}-{:02}T{:02}:{:02}:{:02}Z",
        year,
        m,
        d,
        rem / 3600,
        (rem % 3600) / 60,
        rem % 60
    )
}

/// Make a connected pad work in Azahar, once, without fighting the user.
pub fn ensure_azahar_pad(path: Option<&Path>, force: bool, data_root: Option<&Path>) -> Value {
    let pads_seen = pads();
    ensure_azahar_pad_with(path, force, data_root, &pads_seen)
}

fn ensure_azahar_pad_with(
    path: Option<&Path>,
    force: bool,
    data_root: Option<&Path>,
    pads_seen: &[Value],
) -> Value {
    let target = path
        .map(Path::to_path_buf)
        .unwrap_or_else(|| azahar_config_path(None));
    let mut status = azahar_input_status_with(Some(&target), pads_seen);
    status["changed"] = json!(false);
    if !target.is_file() {
        return status;
    }
    let guid = pads_seen
        .first()
        .and_then(|pad| pad.get("guid"))
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_string();
    let config = read_config(&target);
    let Some(bounds) = section_bounds(&config.lines, "Controls") else {
        return status;
    };
    let indexes = profile_indexes(&config.keys);
    let active = py_int(&kv_get(&config.keys, "profile")).unwrap_or(0);
    let ready = status["ready"].as_bool().unwrap_or(false);
    if ready && !force {
        return status;
    }
    let mut state = read_state(data_root);
    let marker = state
        .get(&target.to_string_lossy().to_string())
        .and_then(Value::as_object)
        .cloned()
        .unwrap_or_default();
    let ours = indexes
        .iter()
        .copied()
        .find(|index| profile_field(&config.keys, *index, "name") == PROFILE_NAME);
    let marker_profile = marker.get("profile").and_then(Value::as_i64);
    if ours.is_some() && !force && marker_profile == ours && active != ours.unwrap() - 1 {
        let profile_name = status["profile"].as_str().unwrap_or("").to_string();
        status["reason"] = json!(format!(
            "{profile_name} is selected. RomMArcade set up {PROFILE_NAME} earlier; \
             pick it in Azahar's Controls settings to use the pad again."
        ));
        status["user_choice"] = json!(true);
        return status;
    }

    let mut profiles: Vec<(i64, Vec<(String, String)>)> = Vec::new();
    for index in &indexes {
        let prefix = format!("profiles\\{index}\\");
        let mut fields: Vec<(String, String)> = Vec::new();
        for (key, parsed) in &config.keys {
            if !key.starts_with(&prefix) || key.matches('\\').count() != 2 {
                continue;
            }
            let field = key[prefix.len()..].to_string();
            let value = match config.raw.iter().find(|(name, _)| name == key) {
                Some((_, raw_value)) => raw_value.clone(),
                None => parsed.clone(),
            };
            fields.push((field, value));
        }
        if !fields.iter().any(|(name, _)| name == "name") {
            let name = profile_field(&config.keys, *index, "name");
            let fallback = if name.is_empty() {
                format!("Profile {index}")
            } else {
                name
            };
            fields.push(("name".to_string(), quote(&fallback)));
        }
        profiles.push((*index, fields));
    }
    let index = match ours {
        Some(found) => found,
        None => {
            if let Some(max) = indexes.last() {
                max + 1
            } else {
                1
            }
        }
    };
    if !profiles.iter().any(|(existing, _)| *existing == index) {
        profiles.push((index, Vec::new()));
    }
    let fields = &mut profiles
        .iter_mut()
        .find(|(existing, _)| *existing == index)
        .expect("the profile row was just ensured")
        .1;
    kv_set(fields, "name", quote(PROFILE_NAME));
    kv_set(fields, "input_maptype", "2".to_string());
    let mapping = pads_seen.first().and_then(|pad| pad["mapping"].as_str());
    for (key, sdl, usual) in PAD_BINDINGS {
        let base = pad_base(mapping.unwrap_or(""), sdl).unwrap_or(usual.to_string());
        kv_set(fields, key, quote(&binding_value(&base, &guid)));
    }
    for (key, value) in PROFILE_EXTRAS.iter().chain(KEYBOARD_EXTRAS.iter()) {
        kv_setdefault(fields, key, quote(value));
    }
    let fields = fields.clone();
    let declared = py_int(&kv_get(&config.keys, "profiles\\size")).unwrap_or(0);
    let size = index
        .max(declared)
        .max(indexes.last().copied().unwrap_or(0));
    let rendered = render_controls(
        &config.lines,
        bounds,
        &config.raw,
        index,
        &fields,
        index - 1,
        size,
    );
    let backup = target.with_file_name(format!(
        "{}.rommarcade.bak",
        target
            .file_name()
            .map(|name| name.to_string_lossy().to_string())
            .unwrap_or_default()
    ));
    let write_result = (|| -> std::io::Result<()> {
        if !backup.exists() {
            fs::write(&backup, fs::read(&target)?)?;
        }
        let temp = target.with_file_name(format!(
            "{}.part",
            target
                .file_name()
                .map(|name| name.to_string_lossy().to_string())
                .unwrap_or_default()
        ));
        fs::write(&temp, rendered.join("\n") + "\n")?;
        fs::rename(&temp, &target)
    })();
    if let Err(error) = write_result {
        status["reason"] = json!(format!("The settings file could not be written: {error}"));
        return status;
    }
    if let Some(root) = data_root {
        let mut record = Map::new();
        record.insert("profile".to_string(), json!(index));
        record.insert("active".to_string(), json!(index - 1));
        record.insert("guid".to_string(), json!(guid));
        record.insert("at".to_string(), json!(utc_iso()));
        state.insert(target.to_string_lossy().to_string(), Value::Object(record));
        write_state(root, &state);
    }
    let mut updated = azahar_input_status_with(Some(&target), pads_seen);
    updated["changed"] = json!(true);
    updated["profile"] = json!(PROFILE_NAME);
    updated["profile_index"] = json!(index);
    updated
}

// -- RPCS3 -----------------------------------------------------------------

const RPCS3_PLAYER: &str = "Player 1 Input:";

/// RPCS3's global pad file.
fn rpcs3_config_path(home: &Path, sandboxed: bool) -> PathBuf {
    let folder = super::launching::rpcs3_folder(home, sandboxed);
    folder.join("input_configs/global/Default.yml")
}

/// The lines below player 1: to a blank line, or a key that is not a pad's.
fn rpcs3_player(lines: &[String]) -> Option<(usize, usize)> {
    const KEYS: [&str; 5] = [
        "Handler",
        "Device",
        "Config",
        "Buddy Device",
        "Saved Configurations",
    ];
    let start = lines
        .iter()
        .position(|line| line.trim_end() == RPCS3_PLAYER)?
        + 1;
    let inside = |line: &String| {
        let nested = line.starts_with([' ', '\t']);
        let key = line.split(':').next().unwrap_or("").trim();
        !line.trim().is_empty() && (nested || KEYS.contains(&key))
    };
    let count = lines[start..]
        .iter()
        .take_while(|line| inside(line))
        .count();
    Some((start, start + count))
}

/// Bind the connected pad as RPCS3's first player.  RPCS3 never does this
/// itself, so a fresh install plays with the keyboard.  Only an empty or
/// keyboard binding, or one to a pad that is gone, is replaced.
fn ensure_rpcs3_pad_with(target: &Path, data_root: &Path, pads_seen: &[Value]) -> Value {
    let text = fs::read_to_string(target).unwrap_or_default();
    let mut lines: Vec<String> = text.lines().map(String::from).collect();
    let player = rpcs3_player(&lines);
    let value = |key: &str| {
        let (start, end) = player?;
        let mut rows = lines[start..end]
            .iter()
            .filter_map(|line| line.split_once(':'));
        let (_, value) = rows.find(|(name, _)| name.trim() == key)?;
        Some(value.trim().trim_matches(['"', '\'']).to_string())
    };
    let handler = value("Handler").unwrap_or_default();
    let device = value("Device").unwrap_or_default();
    let mut status = json!({
        "config": target.to_string_lossy(), "changed": false, "handler": handler,
        "device": device, "pads": pads_seen, "ready": handler == "SDL" && !device.is_empty(),
    });
    let mut stop = |reason: &str| {
        status["reason"] = json!(reason);
        status.clone()
    };
    // RPCS3 finds a pad by the name SDL's layout gives it.
    let named = |pad: &Value| {
        let names = [&pad["label"], &pad["name"]].map(|name| name.as_str().unwrap_or(""));
        let name = names.into_iter().find(|name| !name.is_empty())?;
        Some(name.to_string())
    };
    let names: Vec<_> = pads_seen.iter().filter_map(named).collect();
    let Some(ours) = names.first().map(|name| format!("{name} 1")) else {
        return stop("No controller is connected, so RPCS3 keeps its keyboard bindings.");
    };
    let mut state = read_state(Some(data_root));
    let key = target.to_string_lossy().into_owned();
    let connected = |device: &str| {
        names
            .iter()
            .any(|name| device == name || device.strip_suffix(" 1") == Some(name))
    };
    match handler.as_str() {
        "SDL" if device.is_empty() || connected(&device) => return stop(""),
        "SDL" => {}
        // Bound by us before and back on the keyboard: somebody chose that.
        "" | "null" | "Null" | "Keyboard" => {
            if state.get(&key).is_some_and(|kept| kept["handler"] == "SDL") {
                return stop(
                    "RomMArcade bound this pad earlier; RPCS3 is back on the keyboard, so the \
                     choice belongs to whoever changed it.",
                );
            }
        }
        other => {
            let other = format!(
                "RPCS3 player 1 uses the {other} handler. RomMArcade leaves a handler you chose \
                 alone."
            );
            return stop(&other);
        }
    }
    // A colon or quote in a pad's name would break the file.
    let quoted = if ours.contains([':', '#', '"', '\'']) {
        format!("'{}'", ours.replace('\'', "''"))
    } else {
        ours.clone()
    };
    let (start, end) = player.unwrap_or_else(|| {
        if lines.last().is_some_and(|line| !line.trim().is_empty()) {
            lines.push(String::new());
        }
        lines.push(RPCS3_PLAYER.into());
        lines.push("  Buddy Device: \"\"".into());
        (lines.len() - 1, lines.len())
    });
    let mut body = lines[start..end].to_vec();
    for (at, (key, value)) in [("Handler", "SDL"), ("Device", &quoted)]
        .into_iter()
        .enumerate()
    {
        let is_key = |line: &&mut String| line.split(':').next().unwrap_or("").trim() == key;
        match body.iter_mut().find(is_key) {
            Some(line) => {
                let indent = line.len() - line.trim_start().len();
                *line = format!("{}{key}: {value}", &line[..indent]);
            }
            None => body.insert(at, format!("  {key}: {value}")),
        }
    }
    lines.splice(start..end, body);
    let write = || -> std::io::Result<()> {
        let mut backup = target.as_os_str().to_owned();
        backup.push(".rommarcade.bak");
        if target.is_file() && !Path::new(&backup).exists() {
            fs::copy(target, &backup)?;
        }
        super::saves::write_atomic(target, (lines.join("\n") + "\n").as_bytes())
    };
    if let Err(error) = write() {
        return stop(&format!(
            "The pad configuration could not be written: {error}"
        ));
    }
    state.insert(
        key,
        json!({"handler": "SDL", "device": ours, "at": utc_iso()}),
    );
    write_state(data_root, &state);
    status["changed"] = json!(true);
    status["ready"] = json!(true);
    status["handler"] = json!("SDL");
    status["profile"] = json!(format!("SDL: {ours}"));
    status["device"] = json!(ours);
    status["reason"] = json!("");
    status
}

/// Bind a connected pad before an emulator that does not do so itself starts.
/// Null for every other emulator.
pub fn prepare(emulator: &str, sandboxed: bool, data_root: &Path) -> Value {
    match emulator {
        "azahar" => {
            let file = azahar_file(&home_dir(), sandboxed);
            ensure_azahar_pad(file.as_deref(), false, Some(data_root))
        }
        "rpcs3" => {
            let file = rpcs3_config_path(&home_dir(), sandboxed);
            ensure_rpcs3_pad_with(&file, data_root, &pads())
        }
        _ if cfg!(target_os = "linux") => {
            super::pad_bindings::prepare(emulator, sandboxed, &home_dir(), data_root, &pads())
        }
        _ => Value::Null,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const GUID: &str = "030081b85e0400008e02000014010000";

    const FIXTURE: &str = "[Controls]\ncontroller_hotkey_maptype=0\ncontroller_hotkey_maptype\\default=false\nprofile=1\nprofile\\default=false\nprofiles\\1\\button_a=\"code:88,engine:keyboard\"\nprofiles\\1\\button_a\\default=false\nprofiles\\1\\button_b=\"button:0,engine:sdl,guid:030079f6de280000ff11000001000000,port:0\"\nprofiles\\1\\button_b\\default=false\nprofiles\\1\\name=Default\nprofiles\\1\\name\\default=false\nprofiles\\1\\input_maptype=2\nprofiles\\1\\input_maptype\\default=true\nprofiles\\2\\button_a=\"button:1,engine:sdl,guid:030079f6de280000ff11000001000000,port:0\"\nprofiles\\2\\button_a\\default=false\nprofiles\\2\\name=SD-Default\nprofiles\\2\\name\\default=false\nprofiles\\size=2\n[Core]\ncpu_clock_percentage=100\n";

    fn temp_dir(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "rommarcade-inputs-test-{name}-{}-{}",
            std::process::id(),
            uuid::Uuid::new_v4().simple()
        ));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn pad(name: &str, guid: &str, index: i64) -> Value {
        json!({"index": index, "name": name, "guid": guid})
    }

    fn fixture(name: &str) -> (PathBuf, PathBuf, PathBuf) {
        let root = temp_dir(name);
        let config = root.join("qt-config.ini");
        fs::write(&config, FIXTURE).unwrap();
        let data = root.join("data");
        (root, config, data)
    }

    #[test]
    fn a_profile_written_for_another_pad_is_not_ready() {
        let (_root, config, _data) = fixture("other-pad");
        let pads = vec![pad("Xbox 360 Controller", GUID, 0)];
        let status = azahar_input_status_with(Some(&config), &pads);
        assert_eq!(status["ready"], json!(false));
        assert!(status["reason"].as_str().unwrap().contains("does not bind"));
    }

    #[test]
    fn a_pads_own_layout_decides_its_numbers() {
        // A Steam Deck has its Select where an Xbox pad has the left shoulder.
        let (_root, config, data) = fixture("deck");
        let mut deck = pad("Steam Deck", GUID, 0);
        deck["mapping"] = json!(
            "0300,Steam Deck Controller,a:b0,b:b1,back:b4,dpup:h0.1,leftshoulder:b9,\
             lefttrigger:a4,leftx:a0,lefty:a1,rightx:a2,righty:a3,"
        );
        ensure_azahar_pad_with(Some(&config), false, Some(&data), &[deck]);
        let parsed = read_config(&config);
        let index = profile_indexes(&parsed.keys)
            .into_iter()
            .find(|index| profile_field(&parsed.keys, *index, "name") == PROFILE_NAME)
            .unwrap();
        let field = |name: &str| {
            let value = profile_field(&parsed.keys, index, name);
            value.split(",engine").next().unwrap().to_string()
        };
        assert_eq!(field("button_zl"), "button:9");
        assert_eq!(field("button_select"), "button:4");
        assert_eq!(field("button_l"), "axis:4,threshold:0.5,direction:+");
        assert_eq!(field("c_stick"), "axis_x:2,axis_y:3,deadzone:0.100000");
        assert_eq!(field("button_up"), "hat:0,direction:up");
    }

    #[test]
    #[cfg(target_os = "linux")]
    fn azahars_first_start_has_the_pad() {
        let home = temp_dir("first-azahar");
        let file = azahar_file(&home, true).unwrap();
        assert!(file.starts_with(home.join(".var/app/org.azahar_emu.Azahar")));
        let pads = [pad("Xbox 360 Controller", GUID, 0)];
        let told = ensure_azahar_pad_with(Some(&file), false, Some(&home), &pads);
        assert_eq!(told["changed"], true);
        assert_eq!(told["ready"], true, "{told}");
        assert_eq!(azahar_file(&home, true).unwrap(), file);
    }

    #[test]
    fn rpcs3_is_told_the_name_it_looks_for() {
        let root = temp_dir("rpcs3-label");
        let file = root.join("Default.yml");
        let mut deck = pad("Steam Deck", GUID, 0);
        deck["label"] = json!("Steam Deck Controller");
        let told = ensure_rpcs3_pad_with(&file, &root, &[deck]);
        assert_eq!(told["device"], "Steam Deck Controller 1");
    }

    #[test]
    fn the_connected_pads_guid_is_the_one_written() {
        let (_root, config, data) = fixture("writes");
        let pads = vec![pad("Xbox 360 Controller", GUID, 0)];
        let result = ensure_azahar_pad_with(Some(&config), false, Some(&data), &pads);
        assert_eq!(result["changed"], json!(true));
        let parsed = read_config(&config);
        let index = profile_indexes(&parsed.keys)
            .into_iter()
            .find(|index| profile_field(&parsed.keys, *index, "name") == PROFILE_NAME)
            .unwrap();
        assert_eq!(
            profile_field(&parsed.keys, index, "button_a"),
            format!("button:1,engine:sdl,guid:{GUID},port:0")
        );
        assert_eq!(
            profile_field(&parsed.keys, index, "circle_pad"),
            format!("axis_x:0,axis_y:1,deadzone:0.100000,engine:sdl,guid:{GUID},port:0")
        );
        assert_eq!(
            kv_get(&parsed.keys, "profile"),
            (index - 1).to_string(),
            "the new profile is selected"
        );
        assert_eq!(kv_get(&parsed.keys, "profiles\\size"), index.to_string());
        let text = fs::read_to_string(&config).unwrap();
        assert!(text.contains("[Core]"), "the rest of the file is untouched");
        assert!(
            text.contains("profiles\\1\\name=Default"),
            "existing profiles are kept as they were"
        );
        assert!(text.contains("profiles\\2\\name=SD-Default"));
        assert_eq!(
            profile_field(&parsed.keys, 1, "button_a"),
            "code:88,engine:keyboard"
        );
        assert_eq!(result["profile"], json!(PROFILE_NAME));
        assert_eq!(result["profile_index"], json!(index));
        let state: Value =
            serde_json::from_str(&fs::read_to_string(data.join("input-profiles.json")).unwrap())
                .unwrap();
        let record = state[config.to_string_lossy().to_string()]
            .as_object()
            .unwrap();
        assert_eq!(record["profile"], json!(index));
        assert_eq!(record["active"], json!(index - 1));
        assert_eq!(record["guid"], json!(GUID));
        assert!(record["at"].as_str().unwrap().ends_with('Z'));
    }

    #[test]
    fn only_our_profile_and_the_selection_change() {
        let (_root, config, data) = fixture("untouched");
        let pads = vec![pad("Xbox 360 Controller", GUID, 0)];
        ensure_azahar_pad_with(Some(&config), false, Some(&data), &pads);
        let old_lines: Vec<&str> = FIXTURE.lines().collect();
        let text = fs::read_to_string(&config).unwrap();
        let new_lines: Vec<&str> = text.lines().collect();
        let old_rest: Vec<&str> = old_lines
            .iter()
            .copied()
            .filter(|line| !line.starts_with("profiles\\") && !line.starts_with("profile"))
            .collect();
        let new_rest: Vec<&str> = new_lines
            .iter()
            .copied()
            .filter(|line| !line.starts_with("profiles\\") && !line.starts_with("profile"))
            .collect();
        assert_eq!(old_rest, new_rest);
    }

    #[test]
    fn a_second_launch_does_not_rewrite_a_working_config() {
        let (_root, config, data) = fixture("idempotent");
        let pads = vec![pad("Xbox 360 Controller", GUID, 0)];
        ensure_azahar_pad_with(Some(&config), false, Some(&data), &pads);
        let before = fs::read_to_string(&config).unwrap();
        let again = ensure_azahar_pad_with(Some(&config), false, Some(&data), &pads);
        assert_eq!(again["changed"], json!(false));
        assert_eq!(again["ready"], json!(true));
        assert_eq!(before, fs::read_to_string(&config).unwrap());
    }

    #[test]
    fn without_sdl_the_profile_binds_the_first_port() {
        let (_root, config, data) = fixture("no-sdl");
        ensure_azahar_pad_with(Some(&config), false, Some(&data), &[]);
        let parsed = read_config(&config);
        let index = profile_indexes(&parsed.keys)
            .into_iter()
            .find(|index| profile_field(&parsed.keys, *index, "name") == PROFILE_NAME)
            .unwrap();
        let value = profile_field(&parsed.keys, index, "button_b");
        assert_eq!(value, "button:0,engine:sdl,port:0");
        assert!(!value.contains("guid:"));
    }

    #[test]
    fn the_users_choice_of_another_profile_is_respected() {
        let (_root, config, data) = fixture("user-choice");
        let pads = vec![pad("Xbox 360 Controller", GUID, 0)];
        ensure_azahar_pad_with(Some(&config), false, Some(&data), &pads);
        let parsed = read_config(&config);
        let ours = profile_indexes(&parsed.keys)
            .into_iter()
            .find(|index| profile_field(&parsed.keys, *index, "name") == PROFILE_NAME)
            .unwrap();
        let text = fs::read_to_string(&config)
            .unwrap()
            .replace(&format!("profile={}", ours - 1), "profile=0");
        fs::write(&config, text).unwrap();
        let result = ensure_azahar_pad_with(Some(&config), false, Some(&data), &pads);
        assert_eq!(result["changed"], json!(false));
        assert_eq!(result["user_choice"], json!(true));
    }

    #[test]
    fn a_pad_swap_is_rebound_without_being_asked() {
        let (_root, config, data) = fixture("pad-swap");
        let first = vec![pad("Xbox 360 Controller", GUID, 0)];
        ensure_azahar_pad_with(Some(&config), false, Some(&data), &first);
        let second = vec![pad("8BitDo Pro 2", "0300c82f9f1e0000ff11000001000000", 0)];
        let status = azahar_input_status_with(Some(&config), &second);
        assert_eq!(status["ready"], json!(false));
        let result = ensure_azahar_pad_with(Some(&config), false, Some(&data), &second);
        assert_eq!(result["changed"], json!(true));
        let parsed = read_config(&config);
        let index = profile_indexes(&parsed.keys)
            .into_iter()
            .find(|index| profile_field(&parsed.keys, *index, "name") == PROFILE_NAME)
            .unwrap();
        assert!(profile_field(&parsed.keys, index, "button_a")
            .contains("0300c82f9f1e0000ff11000001000000"));
    }

    #[test]
    fn a_config_without_controls_is_left_alone() {
        let (_root, config, data) = fixture("no-controls");
        fs::write(&config, "[Core]\ncpu_clock_percentage=100\n").unwrap();
        let pads = vec![pad("Xbox 360 Controller", GUID, 0)];
        let result = ensure_azahar_pad_with(Some(&config), false, Some(&data), &pads);
        assert_eq!(result["changed"], json!(false));
    }

    #[test]
    fn a_missing_config_is_reported_not_created() {
        let root = temp_dir("missing");
        let target = root.join("nope.ini");
        let data = root.join("data");
        let pads = vec![pad("Xbox 360 Controller", GUID, 0)];
        let result = ensure_azahar_pad_with(Some(&target), false, Some(&data), &pads);
        assert_eq!(result["changed"], json!(false));
        assert!(!target.exists());
        assert!(result["reason"].as_str().unwrap().contains("first launch"));
    }

    #[test]
    fn the_backup_is_written_once_and_never_over_it() {
        let (_root, config, data) = fixture("backup");
        let pads = vec![pad("Xbox 360 Controller", GUID, 0)];
        ensure_azahar_pad_with(Some(&config), false, Some(&data), &pads);
        let backup = config.with_file_name("qt-config.ini.rommarcade.bak");
        assert!(backup.is_file());
        let first = fs::read_to_string(&backup).unwrap();
        ensure_azahar_pad_with(Some(&config), true, Some(&data), &pads);
        assert_eq!(first, fs::read_to_string(&backup).unwrap());
    }

    #[test]
    fn status_shape_reports_missing_config_and_profiles() {
        let root = temp_dir("status");
        let missing = root.join("absent.ini");
        let pads = vec![pad("Xbox 360 Controller", GUID, 0)];
        let status = azahar_input_status_with(Some(&missing), &pads);
        assert_eq!(status["exists"], json!(false));
        assert_eq!(status["ready"], json!(false));
        assert_eq!(status["profiles"], json!([]));
        assert!(status["reason"].as_str().unwrap().contains("first launch"));
        let config = root.join("qt-config.ini");
        fs::write(&config, FIXTURE).unwrap();
        let status = azahar_input_status_with(Some(&config), &pads);
        assert_eq!(status["profile_index"], json!(2));
        assert_eq!(status["profile"], json!("SD-Default"));
        assert_eq!(
            status["profiles"],
            json!([
                {"index": 1, "name": "Default"},
                {"index": 2, "name": "SD-Default"},
            ])
        );
    }

    #[test]
    fn binding_value_appends_engine_guid_and_port() {
        assert_eq!(
            binding_value("button:1", GUID),
            format!("button:1,engine:sdl,guid:{GUID},port:0")
        );
        assert_eq!(binding_value("button:0", ""), "button:0,engine:sdl,port:0");
        assert_eq!(
            binding_value("axis_x:0,axis_y:1,deadzone:0.100000", GUID),
            format!("axis_x:0,axis_y:1,deadzone:0.100000,engine:sdl,guid:{GUID},port:0")
        );
    }

    #[test]
    fn pads_fall_back_when_no_sdl_is_present() {
        let _ = pads();
    }

    #[test]
    fn rpcs3_gets_the_pad_once_and_a_chosen_handler_stays() {
        let dir = std::env::temp_dir().join(format!("rommarcade-rpcs3-{}", uuid::Uuid::new_v4()));
        fs::create_dir_all(&dir).unwrap();
        let file = dir.join("Default.yml");
        let bind = |pad: &str| ensure_rpcs3_pad_with(&file, &dir, &[json!({"name": pad})]);
        assert_eq!(bind("Pad A")["changed"], true);
        assert_eq!(
            fs::read_to_string(&file).unwrap(),
            "Player 1 Input:\n  Handler: SDL\n  Device: Pad A 1\n  Buddy Device: \"\"\n"
        );
        assert_eq!(bind("Pad A")["changed"], false);
        // Another pad is connected now.
        assert_eq!(bind("Pad: B")["changed"], true);
        assert!(fs::read_to_string(&file)
            .unwrap()
            .contains("  Device: 'Pad: B 1'\n"));
        let keyboard = "Player 1 Input:\n  Handler: Keyboard\n  Device: Keyboard\n  Config:\n    \
                        A: 1\nPlayer 2 Input:\n  Handler: \"Null\"\n";
        fs::write(&file, keyboard).unwrap();
        assert_eq!(bind("Pad A")["changed"], false);
        fs::remove_file(dir.join("input-profiles.json")).unwrap();
        assert_eq!(bind("Pad A")["changed"], true);
        assert_eq!(
            fs::read_to_string(&file).unwrap(),
            keyboard
                .replacen("Keyboard", "SDL", 1)
                .replacen("Keyboard", "Pad A 1", 1)
        );
        let chosen = keyboard.replacen("Keyboard", "DualSense", 1);
        fs::write(&file, &chosen).unwrap();
        assert!(bind("Pad A")["reason"]
            .as_str()
            .unwrap()
            .contains("DualSense"));
        assert_eq!(fs::read_to_string(&file).unwrap(), chosen);
        fs::remove_dir_all(dir).unwrap();
    }
}
