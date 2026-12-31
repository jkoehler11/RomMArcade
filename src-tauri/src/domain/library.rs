//! Library reads: the games-only shelf snapshot, sibling collapsing, genres
//! and paging, ported from `rommarcade/server.py`.
//!
//! The snapshot makes the same RomM requests as Python's `_build_library`
//! (one `/api/roms` page per 500 games, `with_files=true`,
//! `with_provider_metadata=false`) so a stub server counts the same requests.
//! Enrichment that needs the EmuLibrary provider (mapping, install state) is
//! Phase 6; these helpers carry the transport-independent facts it builds on.

use std::collections::{HashMap, HashSet};
use std::sync::LazyLock;
use std::time::{Duration, Instant};

use regex::Regex;
use serde_json::{json, Map, Value};

use crate::domain::romm::{RomMClient, RomMError, RomsQuery};

/// Only a server that never stops counting should meet this: games past it
/// would be missing from every shelf without a word.
pub const MAX_LIBRARY: usize = 50_000;
pub const LIBRARY_TTL: Duration = Duration::from_secs(600);
pub const LIBRARY_PAGE: u32 = 500;

const TOOL_PLATFORMS: [&str; 3] = ["emulators", "cloud", "remoteplay"];
const DOCUMENT_STEMS: [&str; 7] = [
    "readme",
    "license",
    "licence",
    "copying",
    "changelog",
    "notice",
    "authors",
];
const SAVE_FILE_EXTENSIONS: [&str; 20] = [
    ".srm", ".sav", ".state", ".st", ".ss", ".rtc", ".eep", ".fla", ".mpk", ".mcd", ".mem", ".nv",
    ".ps2", ".psu", ".mcr", ".sra", ".frz", ".bcr", ".bcs", ".gci",
];
const TOOL_EXTENSIONS: [&str; 35] = [
    ".sh",
    ".exe",
    ".appimage",
    ".desktop",
    ".bat",
    ".cmd",
    ".py",
    ".dll",
    ".so",
    ".msi",
    ".dmg",
    ".pkg",
    ".deb",
    ".rpm",
    ".txt",
    ".md",
    ".json",
    ".xml",
    ".ini",
    ".cfg",
    ".log",
    ".toml",
    ".yml",
    ".yaml",
    ".lock",
    ".db",
    ".sqlite",
    ".url",
    ".webloc",
    ".xpso",
    ".xsh",
    ".header",
    ".gpd",
    ".d3d12",
    ".rtv",
];
const ROM_FORMAT_SCORES: [(&str, i64); 14] = [
    (".chd", 6),
    (".iso", 6),
    (".rvz", 6),
    (".gcm", 6),
    (".wbfs", 6),
    (".wia", 6),
    (".3ds", 6),
    (".cci", 6),
    (".cia", 5),
    (".nsp", 6),
    (".xci", 6),
    (".nca", 5),
    (".7z", 2),
    (".zip", 2),
];

fn text(value: Option<&Value>) -> String {
    value.and_then(Value::as_str).unwrap_or("").to_string()
}

fn truthy(value: Option<&Value>) -> bool {
    crate::domain::config::truthy(value.unwrap_or(&Value::Null))
}

fn as_int(value: Option<&Value>) -> i64 {
    match value {
        Some(Value::Number(number)) => number
            .as_i64()
            .or_else(|| number.as_f64().map(|f| f as i64))
            .unwrap_or(0),
        Some(Value::String(text)) => text.trim().parse::<i64>().unwrap_or(0),
        Some(Value::Bool(true)) => 1,
        _ => 0,
    }
}

/// Python `os.path.splitext`, which only treats a dot in the basename after
/// the first character as an extension separator.
pub fn splitext(name: &str) -> (String, String) {
    let basename_start = name.rfind('/').map(|idx| idx + 1).unwrap_or(0);
    let basename = &name[basename_start..];
    let mut leading_dots = 0;
    for (idx, ch) in basename.char_indices() {
        if ch != '.' {
            break;
        }
        leading_dots = idx + 1;
    }
    match basename[leading_dots..].rfind('.') {
        Some(offset) => {
            let split = basename_start + leading_dots + offset;
            (name[..split].to_string(), name[split..].to_string())
        }
        None => (name.to_string(), String::new()),
    }
}

fn basename(name: &str) -> &str {
    name.rsplit('/').next().unwrap_or(name)
}

fn platform_rom_extensions(platform: &str) -> &'static [&'static str] {
    match platform {
        "genesis" | "megadrive" => &[".md", ".gen", ".smd", ".bin"],
        "sega32x" => &[".md", ".bin", ".32x"],
        _ => &[],
    }
}

/// Whether a RomM entry is a game rather than an emulator/tool artefact.
pub fn is_game_rom(rom: &Value) -> bool {
    let platform = {
        let fs_slug = text(rom.get("platform_fs_slug"));
        let slug = text(rom.get("platform_slug"));
        let chosen = if fs_slug.is_empty() { slug } else { fs_slug };
        chosen.to_lowercase()
    };
    if TOOL_PLATFORMS.contains(&platform.as_str()) {
        return false;
    }
    let files = rom
        .get("files")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    if files.is_empty() {
        return false;
    }
    let top: Vec<&Value> = files
        .iter()
        .filter(|entry| truthy(entry.get("is_top_level")))
        .collect();
    if top.is_empty() {
        return false;
    }
    let platform_exts = platform_rom_extensions(&platform);
    let tool_files: Vec<&str> = TOOL_EXTENSIONS
        .iter()
        .copied()
        .filter(|ext| !platform_exts.contains(ext))
        .collect();
    for entry in top {
        let name = text(entry.get("file_name"));
        let (_stem, extension) = splitext(&name);
        let extension = extension.to_lowercase();
        let stem = splitext(basename(&name)).0.trim().to_lowercase();
        if DOCUMENT_STEMS.contains(&stem.as_str()) {
            continue;
        }
        if SAVE_FILE_EXTENSIONS.contains(&extension.as_str()) {
            continue;
        }
        if !extension.is_empty() && !tool_files.contains(&extension.as_str()) {
            return true;
        }
    }
    false
}

/// Keep the fields the shelf needs and drop nested file trees.
pub fn trim_rom(rom: &Value) -> Value {
    let mut out = match rom {
        Value::Object(map) => map.clone(),
        other => return other.clone(),
    };
    let files = rom
        .get("files")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    let top: Vec<Value> = files
        .iter()
        .filter(|entry| truthy(entry.get("is_top_level")))
        .map(|entry| {
            let mut trimmed = Map::new();
            for key in ["file_name", "file_size", "is_top_level", "category"] {
                trimmed.insert(
                    key.to_string(),
                    entry.get(key).cloned().unwrap_or(Value::Null),
                );
            }
            Value::Object(trimmed)
        })
        .collect();
    out.insert("files".to_string(), Value::Array(top));
    Value::Object(out)
}

pub fn rom_genres(rom: &Value) -> Vec<String> {
    let Some(metadatum) = rom.get("metadatum").and_then(Value::as_object) else {
        return Vec::new();
    };
    let Some(genres) = metadatum.get("genres").and_then(Value::as_array) else {
        return Vec::new();
    };
    let mut out: Vec<String> = Vec::new();
    for value in genres {
        let name = match value {
            Value::Object(map) => map
                .get("name")
                .map(crate::domain::config::py_string)
                .unwrap_or_default(),
            other => crate::domain::config::py_string(other),
        };
        let name = name.trim().to_string();
        if !name.is_empty() && !out.contains(&name) {
            out.push(name);
        }
    }
    out
}

fn rom_extension(rom: &Value) -> String {
    let files = rom
        .get("files")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    let top: Vec<&Value> = files
        .iter()
        .filter(|entry| truthy(entry.get("is_top_level")))
        .collect();
    let candidates: Vec<&Value> = if top.is_empty() {
        files.iter().collect()
    } else {
        top
    };
    for entry in candidates {
        let name = text(entry.get("file_name"));
        let (_stem, extension) = splitext(&name);
        if !extension.is_empty() {
            return extension.to_lowercase();
        }
    }
    String::new()
}

fn format_score(extension: &str) -> i64 {
    ROM_FORMAT_SCORES
        .iter()
        .find(|(ext, _)| *ext == extension)
        .map(|(_, score)| *score)
        .unwrap_or(3)
}

/// Region and dump tags: `(USA)`, `[!]`.
static BRACKETS: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"\([^)]*\)|\[[^\]]*\]").unwrap());

pub fn rom_name_key(rom: &Value) -> String {
    // An entry RomM could not name has an empty one: its file name tells it
    // apart from the other unnamed entries.
    let name = ["name", "fs_name_no_ext", "fs_name"]
        .iter()
        .map(|key| text(rom.get(*key)))
        .find(|name| !name.is_empty())
        .unwrap_or_default();
    let name = BRACKETS.replace_all(&name, " ");
    let lowered = name.to_lowercase();
    let mut out = String::new();
    let mut pending_space = false;
    for ch in lowered.chars() {
        if ch.is_ascii_lowercase() || ch.is_ascii_digit() {
            if pending_space && !out.is_empty() {
                out.push(' ');
            }
            pending_space = false;
            out.push(ch);
        } else {
            pending_space = true;
        }
    }
    out.trim().to_string()
}

pub fn rom_preference(rom: &Value) -> (i64, i64, i64, i64) {
    (
        if truthy(rom.get("is_main_sibling")) {
            0
        } else {
            1
        },
        -format_score(&rom_extension(rom)),
        -as_int(rom.get("fs_size_bytes")),
        -as_int(rom.get("id")),
    )
}

fn file_stem(rom: &Value) -> String {
    let files = rom
        .get("files")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    let top: Vec<&Value> = files
        .iter()
        .filter(|entry| truthy(entry.get("is_top_level")))
        .collect();
    let chosen: Option<&Value> = if top.is_empty() {
        files.first()
    } else {
        top.into_iter().next()
    };
    let Some(first) = chosen else {
        return String::new();
    };
    let name = text(first.get("file_name"));
    let stem = splitext(basename(&name)).0;
    BRACKETS.replace_all(&stem, " ").trim().to_string()
}

fn stems_compatible(left: &Value, right: &Value) -> bool {
    let left_stem = file_stem(left);
    let right_stem = file_stem(right);
    if left_stem.is_empty() || right_stem.is_empty() {
        return false;
    }
    let serial = Regex::new(
        r"(?i)\b(S[CL]US|S[CL]PS|SLES|S[CL]PM|S[CL]KA|NUS|DOL|GALE|RVL|CTR)[-_ ]?\d{3,5}\b",
    )
    .unwrap();
    if serial.is_match(&left_stem) || serial.is_match(&right_stem) {
        return true;
    }
    let words = |stem: &str| -> HashSet<String> {
        let lowered = stem.to_lowercase();
        let mut out = HashSet::new();
        let mut current = String::new();
        for ch in lowered.chars() {
            if ch.is_ascii_lowercase() || ch.is_ascii_digit() {
                current.push(ch);
            } else if !current.is_empty() {
                out.insert(std::mem::take(&mut current));
            }
        }
        if !current.is_empty() {
            out.insert(current);
        }
        out
    };
    let left_words = words(&left_stem);
    let right_words = words(&right_stem);
    if left_words.is_empty() || right_words.is_empty() {
        return false;
    }
    let intersection = left_words.intersection(&right_words).count();
    let union = left_words.union(&right_words).count();
    (intersection as f64) / (union as f64) >= 0.5
}

/// Mark alternate files of the same game and pick one visible representative.
pub fn collapse_sibling_roms(items: &mut [Value]) {
    let ids: Vec<i64> = items.iter().map(|rom| as_int(rom.get("id"))).collect();
    let mut index_by_id: HashMap<i64, usize> = HashMap::new();
    for (index, id) in ids.iter().enumerate() {
        if items[index].get("id").is_some_and(|value| !value.is_null()) {
            index_by_id.insert(*id, index);
        }
    }
    let count = items.len();
    let mut parent: Vec<usize> = (0..count).collect();
    fn find(parent: &mut [usize], mut value: usize) -> usize {
        while parent[value] != value {
            parent[value] = parent[parent[value]];
            value = parent[value];
        }
        value
    }
    for (index, rom) in items.iter().enumerate() {
        if rom.get("id").is_none_or(Value::is_null) {
            continue;
        }
        if let Some(siblings) = rom.get("sibling_roms").and_then(Value::as_array) {
            for sibling in siblings {
                let sibling_id = as_int(sibling.get("id"));
                if let Some(&other) = index_by_id.get(&sibling_id) {
                    let left = find(&mut parent, index);
                    let right = find(&mut parent, other);
                    if left != right {
                        parent[right] = left;
                    }
                }
            }
        }
    }
    let mut groups: HashMap<usize, Vec<usize>> = HashMap::new();
    for (index, rom) in items.iter().enumerate() {
        if rom.get("id").is_none_or(Value::is_null) {
            continue;
        }
        let root = find(&mut parent, index);
        groups.entry(root).or_default().push(index);
    }
    let mut edits: Vec<(usize, Value, Option<i64>)> = Vec::new();
    for group in groups.values() {
        let mut buckets: Vec<(String, Vec<usize>)> = Vec::new();
        for &index in group {
            let key = rom_name_key(&items[index]);
            match buckets.iter_mut().find(|(existing, _)| *existing == key) {
                Some((_, members)) => members.push(index),
                None => buckets.push((key, vec![index])),
            }
        }
        for (_, same_name) in buckets {
            let mut clusters: Vec<Vec<usize>> = Vec::new();
            for index in same_name {
                let mut placed = false;
                for cluster in clusters.iter_mut() {
                    if cluster
                        .iter()
                        .any(|&other| stems_compatible(&items[index], &items[other]))
                    {
                        cluster.push(index);
                        placed = true;
                        break;
                    }
                }
                if !placed {
                    clusters.push(vec![index]);
                }
            }
            for cluster in clusters {
                if cluster.len() < 2 {
                    continue;
                }
                let representative = *cluster
                    .iter()
                    .min_by_key(|&&index| rom_preference(&items[index]))
                    .unwrap();
                let mut ordered = cluster.clone();
                ordered.sort_by_key(|&index| rom_preference(&items[index]));
                let versions: Vec<Value> = ordered
                    .iter()
                    .map(|&index| {
                        let rom = &items[index];
                        let file_name = rom
                            .get("files")
                            .and_then(Value::as_array)
                            .and_then(|files| files.first())
                            .map(|first| text(first.get("file_name")))
                            .unwrap_or_default();
                        json!({
                            "id": rom.get("id").cloned().unwrap_or(Value::Null),
                            "name": rom.get("name").cloned().unwrap_or(Value::Null),
                            "file_name": file_name,
                            "size": as_int(rom.get("fs_size_bytes")),
                        })
                    })
                    .collect();
                for &index in &cluster {
                    let hidden = if index == representative {
                        None
                    } else {
                        Some(as_int(items[representative].get("id")))
                    };
                    edits.push((index, Value::Array(versions.clone()), hidden));
                }
            }
        }
    }
    for (index, versions, hidden) in edits {
        if let Some(map) = items[index].as_object_mut() {
            map.insert(
                "version_count".to_string(),
                json!(versions.as_array().map(|rows| rows.len()).unwrap_or(1)),
            );
            map.insert("versions".to_string(), versions);
            if let Some(representative) = hidden {
                map.insert("hidden_sibling".to_string(), Value::Bool(true));
                map.insert("version_of".to_string(), json!(representative));
            }
        }
    }
}

// -- visibility -------------------------------------------------------------

pub fn platform_keys_visible(
    keys: &[&str],
    hidden: &HashSet<String>,
    allow: &HashSet<String>,
) -> bool {
    let known: HashSet<String> = keys
        .iter()
        .filter(|key| !key.is_empty())
        .map(|key| key.to_lowercase())
        .collect();
    if known.is_empty() {
        return true;
    }
    if !allow.is_empty() && allow.intersection(&known).next().is_none() {
        return false;
    }
    hidden.intersection(&known).next().is_none()
}

pub fn rom_platform_visible(
    rom: &Value,
    hidden: &HashSet<String>,
    allow: &HashSet<String>,
) -> bool {
    let fs_slug = text(rom.get("platform_fs_slug"));
    let slug = text(rom.get("platform_slug"));
    let platform = text(rom.get("platform"));
    platform_keys_visible(&[&fs_slug, &slug, &platform], hidden, allow)
}

/// Every visible game from the trimmed library, excluding collapsed siblings.
pub fn shelf_roms(
    items: &[Value],
    hidden: &HashSet<String>,
    allow: &HashSet<String>,
) -> Vec<Value> {
    items
        .iter()
        .filter(|rom| !truthy(rom.get("hidden_sibling")))
        .filter(|rom| rom_platform_visible(rom, hidden, allow))
        .cloned()
        .collect()
}

// -- fetching ---------------------------------------------------------------

#[derive(Clone, Debug)]
pub struct FetchReport {
    pub requests: usize,
    pub total: usize,
    /// Every entry RomM counts, games or not.
    pub server_total: usize,
    pub items: Vec<Value>,
    pub elapsed: Duration,
}

/// Build the games-only library snapshot with the same request pattern as
/// Python's `_build_library`: 500-row pages, `with_files=true`, provider
/// metadata off.  One page first; only when RomM reports more does it fetch the
/// remaining offsets (a 2,300-game library is five requests).  `progress` hears
/// how many entries were read, and of how many, after each page.
pub fn fetch_library(
    client: &RomMClient,
    max_library: usize,
    progress: &dyn Fn(usize, usize),
    log: Option<&mut dyn FnMut(&str)>,
) -> Result<FetchReport, RomMError> {
    let started = Instant::now();
    let mut requests = 0usize;
    let fetch_page =
        |client: &RomMClient, offset: u32, requests: &mut usize| -> Result<Value, RomMError> {
            *requests += 1;
            let query = RomsQuery {
                platform_ids: vec![],
                search: None,
                limit: LIBRARY_PAGE,
                offset,
                order_by: None,
                order_dir: "asc".to_string(),
                with_files: true,
                rom_ids: vec![],
                with_provider_metadata: Some(false),
            };
            client.roms(&query)
        };
    let first = fetch_page(client, 0, &mut requests)?;
    let first_items = first
        .get("items")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    let total = first
        .get("total")
        .and_then(Value::as_u64)
        .unwrap_or(first_items.len() as u64) as usize;
    let step = first_items.len();
    let mut batches: Vec<(u32, Vec<Value>)> = vec![(0, first_items)];
    let limit = total.min(max_library);
    let mut read = step;
    progress(read.min(limit), limit);
    if step > 0 && total > 0 {
        let mut offset = step;
        while offset < limit {
            let page = fetch_page(client, offset as u32, &mut requests)?;
            let items = page
                .get("items")
                .and_then(Value::as_array)
                .cloned()
                .unwrap_or_default();
            read += items.len();
            progress(read.min(limit), limit);
            batches.push((offset as u32, items));
            offset += step;
        }
    }
    batches.sort_by_key(|(offset, _)| *offset);
    let mut items: Vec<Value> = Vec::new();
    for (_offset, batch) in batches {
        for rom in batch {
            if is_game_rom(&rom) {
                items.push(trim_rom(&rom));
            }
        }
    }
    collapse_sibling_roms(&mut items);
    let elapsed = started.elapsed();
    if let Some(writer) = log {
        writer(&format!(
            "library: {} games from {} RomM request(s) in {} ms",
            items.len(),
            requests,
            elapsed.as_millis()
        ));
    }
    Ok(FetchReport {
        requests,
        total: items.len(),
        server_total: total,
        items,
        elapsed,
    })
}

// -- genres -----------------------------------------------------------------

pub fn genres_payload(items: &[Value]) -> Value {
    let mut counts: HashMap<String, usize> = HashMap::new();
    let mut spellings: HashMap<String, String> = HashMap::new();
    for rom in items {
        for genre in rom_genres(rom) {
            let key = genre.to_lowercase();
            spellings.entry(key.clone()).or_insert(genre);
            *counts.entry(key).or_insert(0) += 1;
        }
    }
    let mut rows: Vec<(String, usize)> = counts.into_iter().collect();
    rows.sort_by(|(left_key, left_count), (right_key, right_count)| {
        right_count.cmp(left_count).then_with(|| {
            let left_name = spellings
                .get(left_key)
                .map(|s| s.to_lowercase())
                .unwrap_or_default();
            let right_name = spellings
                .get(right_key)
                .map(|s| s.to_lowercase())
                .unwrap_or_default();
            left_name.cmp(&right_name)
        })
    });
    let genres: Vec<Value> = rows
        .iter()
        .map(|(key, count)| {
            json!({
                "name": spellings.get(key).cloned().unwrap_or_else(|| key.clone()),
                "count": count,
            })
        })
        .collect();
    json!({"genres": genres, "total": genres.len()})
}

// -- paging -----------------------------------------------------------------

fn sort_params(sort: &str) -> (&'static str, &'static str) {
    match sort.to_lowercase().as_str() {
        "name" | "title" => ("name", "asc"),
        "name_desc" | "title_desc" => ("name", "desc"),
        "newest" | "added" => ("added", "desc"),
        "oldest" | "added_asc" => ("added", "asc"),
        "size" => ("size", "desc"),
        "size_asc" => ("size", "asc"),
        "platform" => ("platform", "asc"),
        "platform_desc" => ("platform", "desc"),
        "released" => ("released", "desc"),
        "released_asc" => ("released", "asc"),
        "rating" => ("rating", "desc"),
        "rating_asc" => ("rating", "asc"),
        "length" => ("length", "desc"),
        "length_asc" => ("length", "asc"),
        _ => ("name", "asc"),
    }
}

fn platform_name(rom: &Value) -> String {
    let display = text(rom.get("platform_display_name"));
    if !display.trim().is_empty() {
        return display.trim().to_string();
    }
    text(rom.get("platform_name")).trim().to_string()
}

pub fn positive_float(value: Option<&Value>) -> Option<f64> {
    match value {
        Some(Value::Bool(_)) | None => None,
        Some(Value::Number(number)) => number.as_f64().filter(|n| *n > 0.0),
        Some(Value::String(raw)) => raw.trim().parse::<f64>().ok().filter(|n| *n > 0.0),
        _ => None,
    }
}

pub fn release_timestamp_ms(value: Option<&Value>) -> Option<i64> {
    match value {
        Some(Value::Bool(_)) | None => None,
        Some(Value::Number(number)) => number.as_f64().and_then(|n| {
            if n <= 0.0 {
                None
            } else if n < 1e11 {
                Some((n * 1000.0) as i64)
            } else {
                Some(n as i64)
            }
        }),
        Some(Value::String(raw)) => {
            let trimmed = raw.trim();
            if trimmed.is_empty() {
                return None;
            }
            if let Ok(number) = trimmed.parse::<f64>() {
                if number <= 0.0 {
                    return None;
                }
                return Some(if number < 1e11 {
                    (number * 1000.0) as i64
                } else {
                    number as i64
                });
            }
            // ISO date (YYYY-MM-DD, optional time): epoch days at midnight UTC.
            let date_part = trimmed.split('T').next().unwrap_or(trimmed);
            let mut pieces = date_part.split('-');
            let year: i64 = pieces.next()?.parse().ok()?;
            let month: i64 = pieces.next()?.parse().ok()?;
            let day: i64 = pieces.next()?.parse().ok()?;
            let days = days_from_civil(year, month, day);
            Some(days * 86_400_000)
        }
        _ => None,
    }
}

fn days_from_civil(year: i64, month: i64, day: i64) -> i64 {
    let y = if month <= 2 { year - 1 } else { year };
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = y - era * 400;
    let mp = if month > 2 { month - 3 } else { month + 9 };
    let doy = (153 * mp + 2) / 5 + day - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146_097 + doe - 719_468
}

/// `_release_year`: the year of `first_release_date`, whatever shape it has.
pub fn release_year(rom: &Value) -> Option<i64> {
    let released = rom.pointer("/metadatum/first_release_date");
    if let Some(text) = released.and_then(Value::as_str) {
        return text.trim_start().get(..4)?.parse().ok();
    }
    let stamp = release_timestamp_ms(released)?;
    let days = stamp.div_euclid(86_400_000);
    // Off by at most one, so settle it on the calendar itself.
    let guess = 1970 + days.div_euclid(365);
    (guess - 60..=guess + 1)
        .rev()
        .find(|year| days_from_civil(*year, 1, 1) <= days)
}

fn rom_sort_number(rom: &Value, key: &str) -> Option<f64> {
    match key {
        "released" => rom
            .get("metadatum")
            .and_then(|meta| meta.get("first_release_date"))
            .and_then(|value| release_timestamp_ms(Some(value)))
            .map(|value| value as f64),
        "rating" => rom
            .get("metadatum")
            .and_then(|meta| meta.get("average_rating"))
            .and_then(|value| positive_float(Some(value))),
        "length" => rom
            .get("hltb_metadata")
            .and_then(|meta| meta.get("main_story"))
            .and_then(|value| positive_float(Some(value)))
            .map(|value| value as i64 as f64),
        _ => None,
    }
}

/// Order one page of games with the shared sort vocabulary.
pub fn sort_roms(items: &mut Vec<Value>, sort: &str) {
    let (order_by, order_dir) = sort_params(sort);
    let desc = order_dir == "desc";
    match order_by {
        "platform" => {
            items.sort_by(|a, b| {
                text(a.get("name"))
                    .to_lowercase()
                    .cmp(&text(b.get("name")).to_lowercase())
            });
            if desc {
                let mut present: Vec<Value> = items
                    .iter()
                    .filter(|rom| !platform_name(rom).is_empty())
                    .cloned()
                    .collect();
                let missing: Vec<Value> = items
                    .iter()
                    .filter(|rom| platform_name(rom).is_empty())
                    .cloned()
                    .collect();
                present.sort_by(|a, b| {
                    platform_name(b)
                        .to_lowercase()
                        .cmp(&platform_name(a).to_lowercase())
                });
                items.clear();
                items.extend(present);
                items.extend(missing);
            } else {
                items.sort_by(|a, b| {
                    let left = platform_name(a);
                    let right = platform_name(b);
                    (left.is_empty(), left.to_lowercase())
                        .cmp(&(right.is_empty(), right.to_lowercase()))
                });
            }
        }
        "name" => items.sort_by(|a, b| {
            let left = text(a.get("name")).to_lowercase();
            let right = text(b.get("name")).to_lowercase();
            if desc {
                right.cmp(&left)
            } else {
                left.cmp(&right)
            }
        }),
        "size" => items.sort_by(|a, b| {
            let left = as_int(a.get("fs_size_bytes"));
            let right = as_int(b.get("fs_size_bytes"));
            if desc {
                right.cmp(&left)
            } else {
                left.cmp(&right)
            }
        }),
        key @ ("released" | "rating" | "length") => {
            let mut present: Vec<Value> = items
                .iter()
                .filter(|rom| rom_sort_number(rom, key).is_some())
                .cloned()
                .collect();
            let mut missing: Vec<Value> = items
                .iter()
                .filter(|rom| rom_sort_number(rom, key).is_none())
                .cloned()
                .collect();
            present.sort_by(|a, b| {
                text(a.get("name"))
                    .to_lowercase()
                    .cmp(&text(b.get("name")).to_lowercase())
            });
            present.sort_by(|a, b| {
                let left = rom_sort_number(a, key).unwrap_or(0.0);
                let right = rom_sort_number(b, key).unwrap_or(0.0);
                if desc {
                    right
                        .partial_cmp(&left)
                        .unwrap_or(std::cmp::Ordering::Equal)
                } else {
                    left.partial_cmp(&right)
                        .unwrap_or(std::cmp::Ordering::Equal)
                }
            });
            missing.sort_by(|a, b| {
                text(a.get("name"))
                    .to_lowercase()
                    .cmp(&text(b.get("name")).to_lowercase())
            });
            items.clear();
            items.extend(present);
            items.extend(missing);
        }
        _ => items.sort_by(|a, b| {
            let stamp = |rom: &Value| {
                let created = text(rom.get("created_at"));
                if !created.is_empty() {
                    created
                } else {
                    let updated = text(rom.get("updated_at"));
                    if !updated.is_empty() {
                        updated
                    } else {
                        as_int(rom.get("id")).to_string()
                    }
                }
            };
            let left = stamp(a);
            let right = stamp(b);
            if desc {
                right.cmp(&left)
            } else {
                left.cmp(&right)
            }
        }),
    }
}

#[derive(Clone, Debug)]
pub struct PageOptions {
    pub search: String,
    pub limit: usize,
    pub offset: usize,
    pub sort: String,
    pub genres: Vec<String>,
    pub stale: bool,
}

impl Default for PageOptions {
    fn default() -> Self {
        PageOptions {
            search: String::new(),
            limit: 60,
            offset: 0,
            sort: "name".to_string(),
            genres: Vec::new(),
            stale: false,
        }
    }
}

/// Filter, sort and slice one shelf page (raw trimmed rows, pre-enrichment).
pub fn page_library(items: &[Value], options: &PageOptions) -> Value {
    let mut rows: Vec<Value> = items.to_vec();
    let wanted: HashSet<String> = options
        .genres
        .iter()
        .map(|genre| genre.trim().to_lowercase())
        .filter(|genre| !genre.is_empty())
        .collect();
    if !wanted.is_empty() {
        rows.retain(|rom| {
            rom_genres(rom)
                .iter()
                .any(|genre| wanted.contains(&genre.to_lowercase()))
        });
    }
    let term = options.search.trim().to_lowercase();
    if !term.is_empty() {
        rows.retain(|rom| {
            let haystack = [
                text(rom.get("name")),
                text(rom.get("fs_name")),
                text(rom.get("platform_display_name")),
                text(rom.get("platform_fs_slug")),
            ]
            .iter()
            .any(|value| value.to_lowercase().contains(&term));
            haystack
        });
    }
    sort_roms(&mut rows, &options.sort);
    let total = rows.len();
    let limit = options.limit.max(1);
    let page: Vec<Value> = rows.into_iter().skip(options.offset).take(limit).collect();
    json!({
        "items": page,
        "total": total,
        "limit": limit,
        "offset": options.offset,
        "stale": options.stale,
    })
}

// -- cache ------------------------------------------------------------------

#[derive(Debug)]
pub struct LibraryCache {
    ttl: Duration,
    inner: std::sync::Mutex<Option<(Instant, Vec<Value>)>>,
}

impl LibraryCache {
    pub fn new(ttl: Duration) -> Self {
        LibraryCache {
            ttl,
            inner: std::sync::Mutex::new(None),
        }
    }

    pub fn get(&self) -> Option<Vec<Value>> {
        let guard = self.inner.lock().unwrap();
        let (stamp, items) = guard.as_ref()?;
        if stamp.elapsed() < self.ttl {
            Some(items.clone())
        } else {
            None
        }
    }

    pub fn set(&self, items: Vec<Value>) {
        let mut guard = self.inner.lock().unwrap();
        *guard = Some((Instant::now(), items));
    }

    pub fn invalidate(&self) {
        let mut guard = self.inner.lock().unwrap();
        *guard = None;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{Read, Write};
    use std::net::TcpListener;
    use std::sync::{Arc, Mutex};
    use std::thread;

    fn rom(id: i64, name: &str, file: &str, platform: &str) -> Value {
        json!({
            "id": id,
            "name": name,
            "fs_name": file,
            "platform_fs_slug": platform,
            "platform_slug": platform,
            "fs_size_bytes": 1000 + id,
            "files": [{"file_name": file, "file_size": 1000 + id, "is_top_level": true, "category": "game"}],
            "metadatum": {"genres": ["Action"]}
        })
    }

    #[test]
    fn tool_entries_and_document_only_rows_are_not_games() {
        let game = rom(1, "Mario", "Mario.nes", "nes");
        assert!(is_game_rom(&game));
        let tool_folder = json!({"id": 2, "platform_fs_slug": "xbox360",
            "files": [{"file_name": "cache/x.cache", "is_top_level": false}]});
        assert!(!is_game_rom(&tool_folder));
        let readme_only = json!({"id": 3, "platform_fs_slug": "nes",
            "files": [{"file_name": "README.txt", "is_top_level": true}]});
        assert!(!is_game_rom(&readme_only));
        let tool_platform = json!({"id": 4, "platform_fs_slug": "emulators",
            "files": [{"file_name": "xenia.exe", "is_top_level": true}]});
        assert!(!is_game_rom(&tool_platform));
        // A Genesis dump is a .md on a platform whose ROM extension is .md.
        let genesis = json!({"id": 5, "platform_fs_slug": "genesis",
            "files": [{"file_name": "Sonic.md", "is_top_level": true}]});
        assert!(is_game_rom(&genesis));
        // Saves beside the ROM are never games.
        let save_only = json!({"id": 6, "platform_fs_slug": "nes",
            "files": [{"file_name": "Mario.srm", "is_top_level": true}]});
        assert!(!is_game_rom(&save_only));
    }

    #[test]
    fn trim_rom_keeps_only_top_level_file_names() {
        let rom = json!({
            "id": 1, "name": "Mario", "files": [
                {"file_name": "Mario.nes", "file_size": 10, "is_top_level": true, "category": "game", "hashes": {"crc": "x"}, "archive_members": [1]},
                {"file_name": "patch.ips", "file_size": 2, "is_top_level": false, "category": "patch"}
            ]
        });
        let trimmed = trim_rom(&rom);
        let files = trimmed["files"].as_array().unwrap();
        assert_eq!(files.len(), 1);
        assert_eq!(files[0]["file_name"], json!("Mario.nes"));
        assert!(files[0].get("hashes").is_none());
        assert_eq!(trimmed["name"], json!("Mario"));
    }

    #[test]
    fn sibling_collapse_needs_matching_stems_and_hides_only_non_representatives() {
        let mut items = vec![
            json!({"id": 1, "name": "Super Mario RPG", "fs_name": "Super Mario RPG.sfc",
                "platform_fs_slug": "snes", "fs_size_bytes": 100,
                "files": [{"file_name": "Super Mario RPG.sfc", "is_top_level": true}],
                "sibling_roms": [{"id": 2}]}),
            json!({"id": 2, "name": "Super Mario RPG", "fs_name": "Super Mario RPG (reward).zip",
                "platform_fs_slug": "snes", "fs_size_bytes": 200,
                "files": [{"file_name": "Super Mario RPG (reward).zip", "is_top_level": true}]}),
            json!({"id": 3, "name": "Super Mario RPG", "fs_name": "Super Mario All-Stars.zip",
                "platform_fs_slug": "snes", "fs_size_bytes": 300,
                "files": [{"file_name": "Super Mario All-Stars.zip", "is_top_level": true}],
                "sibling_roms": [{"id": 1}]}),
        ];
        collapse_sibling_roms(&mut items);
        assert_eq!(items[0]["version_count"], json!(2));
        assert_eq!(items[0]["versions"].as_array().unwrap().len(), 2);
        assert!(items[0].get("hidden_sibling").is_none());
        assert_eq!(items[1]["hidden_sibling"], json!(true));
        assert_eq!(items[1]["version_of"], json!(1));
        // Super Mario All-Stars shares too few filename words: not merged.
        assert!(items[2].get("version_count").is_none());
    }

    #[test]
    fn genres_are_folded_for_counting_and_keep_first_spelling() {
        let items = vec![
            json!({"id": 1, "metadatum": {"genres": ["Action", "RPG"]}}),
            json!({"id": 2, "metadatum": {"genres": [{"name": "action"}, "Puzzle"]}}),
            json!({"id": 3, "metadatum": {"genres": ["Puzzle", "RPG"]}}),
            json!({"id": 4}),
        ];
        let payload = genres_payload(&items);
        assert_eq!(payload["total"], json!(3));
        let rows = payload["genres"].as_array().unwrap();
        // Count 2 ties are broken by the spelling's lowercase name.
        assert_eq!(rows[0]["name"], json!("Action"));
        assert_eq!(rows[0]["count"], json!(2));
        assert_eq!(rows[1]["name"], json!("Puzzle"));
    }

    #[test]
    fn paging_filters_by_search_genre_sorts_and_slices() {
        let mut items = Vec::new();
        for (id, name, genre) in [
            (1, "Zelda", "Adventure"),
            (2, "Mario", "Platform"),
            (3, "Metroid", "Adventure"),
        ] {
            let mut rom = rom(id, name, &format!("{name}.nes"), "nes");
            rom["metadatum"] = json!({"genres": [genre]});
            items.push(rom);
        }
        let all = page_library(&items, &PageOptions::default());
        assert_eq!(all["total"], json!(3));
        assert_eq!(all["items"][0]["name"], json!("Mario"));

        let page = page_library(
            &items,
            &PageOptions {
                offset: 1,
                limit: 1,
                sort: "name".to_string(),
                ..Default::default()
            },
        );
        assert_eq!(page["total"], json!(3));
        assert_eq!(page["items"].as_array().unwrap().len(), 1);
        assert_eq!(page["items"][0]["name"], json!("Metroid"));

        let by_genre = page_library(
            &items,
            &PageOptions {
                genres: vec!["adventure".to_string()],
                sort: "name_desc".to_string(),
                ..Default::default()
            },
        );
        assert_eq!(by_genre["total"], json!(2));
        assert_eq!(by_genre["items"][0]["name"], json!("Zelda"));

        let found = page_library(
            &items,
            &PageOptions {
                search: "met".to_string(),
                ..Default::default()
            },
        );
        assert_eq!(found["total"], json!(1));
    }

    /// A stub that answers `/api/roms` pages from a fixed list and counts hits.
    fn stub_romm(total: usize) -> (String, Arc<Mutex<Vec<String>>>) {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let seen: Arc<Mutex<Vec<String>>> = Arc::new(Mutex::new(Vec::new()));
        let seen_clone = seen.clone();
        thread::spawn(move || {
            for stream in listener.incoming() {
                let Ok(mut stream) = stream else { continue };
                let mut buffer = Vec::new();
                let mut temp = [0u8; 4096];
                loop {
                    let n = stream.read(&mut temp).unwrap_or(0);
                    if n == 0 {
                        break;
                    }
                    buffer.extend_from_slice(&temp[..n]);
                    if buffer.windows(4).any(|w| w == b"\r\n\r\n") {
                        break;
                    }
                }
                let head = String::from_utf8_lossy(&buffer).to_string();
                let target = head
                    .lines()
                    .next()
                    .and_then(|line| line.split(' ').nth(1))
                    .unwrap_or("")
                    .to_string();
                seen_clone.lock().unwrap().push(target.clone());
                let offset: usize = target
                    .split("offset=")
                    .nth(1)
                    .and_then(|rest| rest.split('&').next())
                    .and_then(|value| value.parse().ok())
                    .unwrap_or(0);
                let count = total.saturating_sub(offset).min(500);
                let items: Vec<Value> = (0..count)
                    .map(|index| {
                        rom(
                            (offset + index + 1) as i64,
                            &format!("Game {}", offset + index),
                            &format!("game{}.nes", offset + index),
                            "nes",
                        )
                    })
                    .collect();
                let payload =
                    json!({"items": items, "total": total, "limit": 500, "offset": offset})
                        .to_string();
                let response = format!(
                    "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                    payload.len(),
                    payload
                );
                let _ = stream.write_all(response.as_bytes());
            }
        });
        (format!("http://127.0.0.1:{port}"), seen)
    }

    #[test]
    fn a_library_read_makes_the_same_number_of_requests_as_python() {
        // 1,234 games at 500 per page: Python makes 1 + 2 = 3 requests.
        let (base, seen) = stub_romm(1234);
        let client = RomMClient::new(&base, None, true, None).unwrap();
        let mut logged: Vec<String> = Vec::new();
        let mut logger = |message: &str| logged.push(message.to_string());
        let steps = std::cell::RefCell::new(Vec::new());
        let progress = |read, total| steps.borrow_mut().push((read, total));
        let report = fetch_library(&client, MAX_LIBRARY, &progress, Some(&mut logger)).unwrap();
        assert_eq!(steps.take(), [(500, 1234), (1000, 1234), (1234, 1234)]);
        let requests = seen.lock().unwrap().clone();
        assert_eq!(requests.len(), 3, "one page plus two offsets: {requests:?}");
        assert_eq!(report.requests, 3);
        assert_eq!(report.total, 1234);
        assert!(requests[0].starts_with("/api/roms?limit=500&offset=0&with_total=true"));
        assert!(requests[0].contains("with_files=true"));
        assert!(requests[0].contains("with_provider_metadata=false"));
        assert!(requests[1].contains("offset=500"));
        assert!(requests[2].contains("offset=1000"));
        assert_eq!(logged.len(), 1, "one summary line: {logged:?}");
        // The summary prints the request count (counted) and wall time separately.
        assert!(logged[0].contains("3 RomM request(s)"), "{}", logged[0]);
        assert!(logged[0].contains(" ms"), "{}", logged[0]);
    }

    #[test]
    fn a_short_library_is_one_request() {
        let (base, seen) = stub_romm(3);
        let client = RomMClient::new(&base, None, true, None).unwrap();
        let report = fetch_library(&client, MAX_LIBRARY, &|_, _| (), None).unwrap();
        assert_eq!(report.requests, 1);
        assert_eq!(seen.lock().unwrap().len(), 1);
        assert_eq!(report.total, 3);
    }

    #[test]
    fn shelf_excludes_hidden_platforms_and_siblings() {
        let items = vec![
            json!({"id": 1, "platform_fs_slug": "nes"}),
            json!({"id": 2, "platform_fs_slug": "gb"}),
            json!({"id": 3, "platform_fs_slug": "nes", "hidden_sibling": true}),
        ];
        let hidden: HashSet<String> = ["gb".to_string()].into_iter().collect();
        let shelf = shelf_roms(&items, &hidden, &HashSet::new());
        assert_eq!(shelf.len(), 1);
        assert_eq!(shelf[0]["id"], json!(1));
        let allow: HashSet<String> = ["nes".to_string()].into_iter().collect();
        assert!(rom_platform_visible(&items[0], &hidden, &allow));
        assert!(!rom_platform_visible(&items[1], &hidden, &allow));
    }

    #[test]
    fn unnamed_entries_are_told_apart_by_their_files() {
        let rom = |id: i64, file: &str| {
            json!({"id": id, "name": "", "fs_name": file, "sibling_roms": [{"id": 1}, {"id": 2}],
                   "files": [{"file_name": file, "is_top_level": true}]})
        };
        let mut items = vec![rom(1, "Mario (USA).chd"), rom(2, "Mario 2 (USA).a26")];
        collapse_sibling_roms(&mut items);
        assert!(items.iter().all(|rom| rom.get("version_count").is_none()));
        let mut items = vec![rom(1, "Mario (USA).nes"), rom(2, "Mario (Japan).nes")];
        collapse_sibling_roms(&mut items);
        assert_eq!(items[0]["version_count"], 2);
    }
}
