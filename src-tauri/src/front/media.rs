//! The image and document routes: RomM's bytes, without its token in the page.
//!
//! Ports of `_cover`, `_hero`, `_badge`, `_platform_icon`, `_state_screenshot`,
//! `_collection_cover` and the `media_*` methods of `rommarcade/server.py`.
//! The cache files keep Python's names and shape, so both halves share them.

use std::io::Read;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Mutex, PoisonError};
use std::time::{Duration, Instant};

use serde_json::{json, Value};
use sha2::{Digest, Sha256};

use crate::commands::core::{
    active_client, active_server_id, art_key, fetch_detail_rom, int_of, or_empty, remember_art,
    remembered_art, rom_achievements_from, rom_media_from, visibility_sets, CommandError,
    CoreState, VIRTUAL_KINDS,
};
use crate::commands::platforms::platforms;
use crate::commands::saves;
use crate::commands::shelf::cached_rom;
use crate::domain::library::rom_platform_visible;
use crate::domain::romm::{quote_segment, RomMClient, RomMError, USER_AGENT};

use super::{Body, Reply, Request};

const MB: u64 = 1024 * 1024;
const COVER_LIMIT: u64 = 12 * MB;
const HERO_LIMIT: u64 = 12 * MB;
const BADGE_LIMIT: u64 = MB;
const ICON_LIMIT: u64 = 2 * MB;
const LOGO_LIMIT: u64 = 2 * MB;
const SCREENSHOT_LIMIT: u64 = 4 * MB;
const MEDIA_LIMIT: u64 = 64 * MB;

type Answer = Result<Reply, CommandError>;

/// The reply for a route this module owns, or `None` for any other path.
pub fn route(core: &CoreState, request: &Request) -> Option<Answer> {
    let path = request.path.strip_prefix("/api/")?;
    let parts: Vec<&str> = path.split('/').collect();
    let id = |text: &str| {
        text.bytes()
            .all(|byte| byte.is_ascii_digit())
            .then(|| text.parse::<i64>().ok())
            .flatten()
    };
    let answer = match parts.as_slice() {
        ["cover", rom] => cover(core, id(rom)?, request.query("size")),
        ["hero", rom] => hero(core, id(rom)?),
        ["badge", rom, badge] => self::badge(core, id(rom)?, id(badge)?, request.flag("lock")),
        ["screenshot" | "state-screenshot", shot] => screenshot(core, id(shot)?),
        ["saves", save, "download"] => save_file(core, id(save)?, request.query("core")),
        ["platform-logo", platform] => platform_logo(core, id(platform)?),
        ["platform-icon", key] if icon_name(key) => {
            platform_icon(core, &key.to_lowercase(), request.query("alt"))
        }
        // The other methods on these paths are not reads, so never get here.
        ["media", rom, "manual"] => manual(core, id(rom)?),
        ["media", rom, "doc", file] => document(core, id(rom)?, id(file)?),
        ["media", rom, "asset"] => asset(core, id(rom)?, request.query("path")),
        ["music", "stream", track] => {
            music_stream(core, id(track)?, request.header("range").unwrap_or(""))
        }
        ["video", rom] => video(core, id(rom)?, request.header("range").unwrap_or("")),
        ["music", "cover", track] => music_cover(core, id(track)?),
        ["collections", "virtual", "cover"] => virtual_cover(
            core,
            request.query("id"),
            id(request.query("index")).map(|index| index as usize),
            request.query("type"),
        ),
        ["collections", collection, "cover"] => {
            collection_cover(core, id(collection)?, None, request.flag("smart"))
        }
        ["collections", collection, "cover", index] => collection_cover(
            core,
            id(collection)?,
            Some(id(index)? as usize),
            request.flag("smart"),
        ),
        _ => return None,
    };
    Some(answer)
}

fn icon_name(name: &str) -> bool {
    name.len() <= 81
        && name.starts_with(|ch: char| ch.is_ascii_alphanumeric())
        && name
            .bytes()
            .all(|byte| byte.is_ascii_alphanumeric() || b"._-".contains(&byte))
}

/// One save from RomM as a file for this computer.
fn save_file(core: &CoreState, save_id: i64, for_core: &str) -> Answer {
    let for_core = for_core.trim();
    let save = saves::download(core, save_id, for_core)?;
    let kind = match save.content_type.as_str() {
        "" => "application/octet-stream",
        kind => kind,
    };
    let mut reply = Reply::bytes(kind, "no-store", save.data);
    let name = quote_segment(&save.name);
    let disposition = format!("attachment; filename*=UTF-8''{name}");
    reply.headers.push(("Content-Disposition", disposition));
    // Whether RomM converted the file for this machine's emulator.
    let converted = if save.converted { "1" } else { "0" };
    let said = ("X-RomMArcade-Converted", converted.to_string());
    reply.headers.push(said);
    Ok(reply)
}

// -- shared pieces ----------------------------------------------------------

fn server_id(core: &CoreState) -> Result<String, CommandError> {
    let id = active_server_id(core.status.config());
    // The id names a cache folder; it must stay one path component.
    if id.is_empty() || id.contains(['/', '\\']) || id == ".." {
        return Err(CommandError::new(404, "No server configured."));
    }
    Ok(id)
}

/// Trust the bytes over the header: RomM serves JPEGs from .png covers.
fn image_type(data: &[u8], declared: &str) -> String {
    let text = data.trim_ascii_start();
    let known = if data.starts_with(b"\xff\xd8\xff") {
        "image/jpeg"
    } else if data.starts_with(b"\x89PNG\r\n\x1a\n") {
        "image/png"
    } else if data.starts_with(b"GIF8") {
        "image/gif"
    } else if data.starts_with(b"RIFF") && data.get(8..12) == Some(b"WEBP") {
        "image/webp"
    } else if text.starts_with(b"<?xml") || text.starts_with(b"<svg ") {
        "image/svg+xml"
    } else if declared.starts_with("image/") {
        declared
    } else {
        "application/octet-stream"
    };
    known.to_string()
}

/// RomM's answer, read up to one byte past `limit` so the caller can tell.
fn fetch(
    client: &RomMClient,
    path: &str,
    seconds: u64,
    limit: u64,
) -> Result<(String, Vec<u8>), CommandError> {
    let response = client
        .open(path, &[], Some(Duration::from_secs(seconds)), &[])
        .map_err(CommandError::from_romm)?;
    read_limited(response, limit)
}

/// Artwork RomM only knows by its provider's address, fetched here because the
/// address can carry the server's provider credentials.
fn fetch_absolute(url: &str, limit: u64) -> Result<(String, Vec<u8>), CommandError> {
    let failed = |error: reqwest::Error| {
        // Without the URL: see above.
        CommandError::new(502, error.without_url().to_string())
    };
    let response = crate::domain::tls::roots(reqwest::blocking::Client::builder())
        .user_agent(USER_AGENT)
        .timeout(Duration::from_secs(25))
        .build()
        .and_then(|client| client.get(url).send())
        .and_then(|response| response.error_for_status())
        .map_err(failed)?;
    read_limited(response, limit)
}

fn read_limited(
    response: reqwest::blocking::Response,
    limit: u64,
) -> Result<(String, Vec<u8>), CommandError> {
    let declared = response
        .headers()
        .get("content-type")
        .and_then(|value| value.to_str().ok())
        .unwrap_or("")
        .to_string();
    let mut data = Vec::new();
    response
        .take(limit + 1)
        .read_to_end(&mut data)
        .map_err(|error| CommandError::new(502, format!("RomM stopped answering: {error}")))?;
    Ok((declared, data))
}

fn is_absolute(reference: &str) -> bool {
    reference.starts_with("http://") || reference.starts_with("https://")
}

/// `urlsplit(reference).path` for an absolute address, anything else as it is.
fn path_of(reference: &str) -> String {
    if !is_absolute(reference) {
        return reference.to_string();
    }
    reqwest::Url::parse(reference)
        .map(|url| super::percent_decode(url.path(), false))
        .unwrap_or_default()
}

/// One cached picture: `<name>.img` beside `<name>.img.json` with its type.
struct CacheFile {
    path: PathBuf,
}

impl CacheFile {
    fn new(core: &CoreState, kind: &str, server: &str, name: &str) -> Self {
        CacheFile {
            path: core
                .cache_dir
                .join(kind)
                .join(server)
                .join(format!("{name}.img")),
        }
    }

    fn meta(&self) -> PathBuf {
        let mut name = self.path.as_os_str().to_owned();
        name.push(".json");
        PathBuf::from(name)
    }

    fn read(&self, default_type: &str, cache: &str) -> Option<Reply> {
        let meta: Value = serde_json::from_slice(&std::fs::read(self.meta()).ok()?).ok()?;
        let data = std::fs::read(&self.path).ok()?;
        let content_type = or_empty(meta.get("type"));
        let content_type = if content_type.is_empty() {
            default_type
        } else {
            &content_type
        };
        Some(Reply::bytes(content_type, cache, data))
    }

    /// A full disk or a read-only cache must not cost the page its picture.
    fn write(&self, data: &[u8], meta: &Value) {
        let result = self
            .path
            .parent()
            .map_or(Ok(()), std::fs::create_dir_all)
            .and_then(|()| replace(&self.path, data))
            .and_then(|()| replace(&self.meta(), meta.to_string().as_bytes()));
        if let Err(error) = result {
            println!("rommarcade: media cache: {error}");
        }
    }
}

/// Write beside the target and rename, under a name no other request uses.
fn replace(path: &Path, data: &[u8]) -> std::io::Result<()> {
    static NEXT: AtomicU64 = AtomicU64::new(0);
    let mut temp = path.as_os_str().to_owned();
    temp.push(format!(
        ".{}-{}.tmp",
        std::process::id(),
        NEXT.fetch_add(1, Ordering::Relaxed)
    ));
    std::fs::write(&temp, data)?;
    std::fs::rename(&temp, path).inspect_err(|_| {
        let _ = std::fs::remove_file(&temp);
    })
}

// -- pictures ---------------------------------------------------------------

/// The game's row: from the shelf already in memory, else from RomM.
fn rom_row(core: &CoreState, rom_id: i64) -> Result<Value, CommandError> {
    let config = core.status.config();
    if let Some(row) = cached_rom(core, rom_id) {
        let (hidden, allow) = visibility_sets(config);
        if rom_platform_visible(&row, &hidden, &allow) {
            return Ok(row);
        }
    }
    fetch_detail_rom(core, &active_client(config)?, rom_id)
}

fn first_text(row: &Value, keys: &[&str]) -> String {
    keys.iter()
        .map(|key| or_empty(row.get(*key)))
        .find(|text| !text.is_empty())
        .unwrap_or_default()
}

fn cover(core: &CoreState, rom_id: i64, size: &str) -> Answer {
    const CACHE: &str = "max-age=86400";
    let server = server_id(core)?;
    let small = size.to_lowercase().starts_with('s');
    let size = if small { "small" } else { "large" };
    let file = CacheFile::new(
        core,
        "covers",
        &server,
        &format!("{server}-{rom_id}-{size}"),
    );
    if let Some(reply) = file.read("image/png", CACHE) {
        return Ok(reply);
    }
    let rom = rom_row(core, rom_id)?;
    let keys: &[&str] = if small {
        &["path_cover_small", "path_cover_large", "url_cover"]
    } else {
        &["path_cover_large", "url_cover"]
    };
    let relative = first_text(&rom, keys);
    if relative.is_empty() {
        return Err(CommandError::new(404, "This game has no cover art."));
    }
    let client = active_client(core.status.config())?;
    let (declared, data) = fetch(&client, &path_of(&relative), 30, COVER_LIMIT)?;
    if data.len() as u64 > COVER_LIMIT {
        return Err(CommandError::new(
            502,
            "That cover is larger than RomMArcade will cache.",
        ));
    }
    let content_type = image_type(&data, &declared);
    file.write(&data, &json!({"type": content_type}));
    Ok(Reply::bytes(&content_type, CACHE, data))
}

/// Album art for one track: RomM holds the cover it read from the file.
fn music_cover(core: &CoreState, file_id: i64) -> Answer {
    const CACHE: &str = "max-age=604800";
    let server = server_id(core)?;
    let reference = core
        .music
        .source(&server, file_id)
        .map(|source| source.cover)
        .filter(|cover| !cover.is_empty())
        .ok_or_else(|| CommandError::new(404, "That track has no album art."))?;
    let file = CacheFile::new(core, "music", &server, &file_id.to_string());
    if let Some(reply) = file.read("image/jpeg", CACHE) {
        return Ok(reply);
    }
    let client = active_client(core.status.config())?;
    let (declared, data) = fetch(&client, &path_of(&reference), 30, COVER_LIMIT)?;
    if data.len() as u64 > COVER_LIMIT {
        return Err(CommandError::new(
            502,
            "That image is larger than RomMArcade will cache.",
        ));
    }
    let content_type = image_type(&data, &declared);
    file.write(&data, &json!({"type": content_type}));
    Ok(Reply::bytes(&content_type, CACHE, data))
}

/// One track's bytes as RomM sends them, with the player's `Range` passed on.
fn music_stream(core: &CoreState, file_id: i64, range: &str) -> Answer {
    let path = core
        .music
        .source(&server_id(core)?, file_id)
        .map(|source| source.stream)
        .filter(|stream| !stream.is_empty())
        .ok_or_else(|| {
            CommandError::new(
                404,
                "That track is not loaded any more: open the album again.",
            )
        })?;
    stream(core, &path, range, "audio/mpeg")
}

/// A file of RomM's for the page's player, a `Range` at a time.
fn stream(core: &CoreState, path: &str, range: &str, fallback: &str) -> Answer {
    let headers: Vec<(String, String)> = (!range.is_empty())
        .then(|| ("Range".to_string(), range.to_string()))
        .into_iter()
        .collect();
    let response = active_client(core.status.config())?
        .open_stream(path, Duration::from_secs(120), &headers)
        .map_err(|error| {
            CommandError::new(if error.status == 404 { 404 } else { 502 }, error.message)
        })?;
    let header = |name: &str| {
        let value = response.headers().get(name)?.to_str().ok()?;
        Some(value.to_string())
    };
    let mut headers = vec![
        (
            "Content-Type",
            header("content-type").unwrap_or_else(|| fallback.to_string()),
        ),
        ("Accept-Ranges", "bytes".to_string()),
        ("Cache-Control", "private, max-age=3600".to_string()),
    ];
    if let Some(range) = header("content-range") {
        headers.push(("Content-Range", range));
    }
    let length = header("content-length").and_then(|length| length.parse().ok());
    Ok(Reply {
        status: if response.status().as_u16() == 206 {
            206
        } else {
            200
        },
        headers,
        body: Body::Stream(Box::new(response), length),
    })
}

/// A game's gameplay video as RomM keeps it, when the page can play its format.
///
/// `path_video` is RomM's own pick; an older RomM has only the scraped paths.
pub(crate) fn video_of(rom: &Value) -> Option<(String, &'static str)> {
    let picked = [
        "/path_video",
        "/ss_metadata/video_path",
        "/ss_metadata/video_normalized_path",
        "/gamelist_metadata/video_path",
        "/launchbox_metadata/video_path",
    ]
    .into_iter()
    .map(|pointer| or_empty(rom.pointer(pointer)).trim().to_string())
    .find(|path| !path.is_empty())?;
    let file = picked.split(['?', '#']).next().unwrap_or("");
    let kind = match file.rsplit('.').next()?.to_lowercase().as_str() {
        "mp4" | "m4v" => "video/mp4",
        "webm" => "video/webm",
        _ => return None,
    };
    let path = if picked.starts_with('/') {
        picked
    } else {
        format!("/assets/romm/resources/{picked}")
    };
    crate::domain::media::is_media_asset_path(&path).then_some((path, kind))
}

/// The game's video.  A player asks for it in pieces, and again at every loop,
/// so where the last one is stored is kept rather than asked of RomM each time.
fn video(core: &CoreState, rom_id: i64, range: &str) -> Answer {
    type Kept = (String, i64, Instant, (String, &'static str));
    static LAST: Mutex<Option<Kept>> = Mutex::new(None);
    const KEPT: Duration = Duration::from_secs(300);
    let server = server_id(core)?;
    let last = || LAST.lock().unwrap_or_else(PoisonError::into_inner);
    let known = last().as_ref().and_then(|(of, id, at, found)| {
        (*of == server && *id == rom_id && at.elapsed() < KEPT).then(|| found.clone())
    });
    let (path, kind) = match known {
        Some(found) => found,
        None => {
            let client = active_client(core.status.config())?;
            let found = video_of(&fetch_detail_rom(core, &client, rom_id)?)
                .ok_or_else(|| CommandError::new(404, "This game has no video."))?;
            *last() = Some((server, rom_id, Instant::now(), found.clone()));
            found
        }
    };
    stream(core, &path, range, kind)
}

/// Wide artwork for a game's banner, best first (`_hero_candidates`).
pub(crate) fn hero_candidates(rom: &Value) -> Vec<(&'static str, String)> {
    let mut out: Vec<(&'static str, String)> = Vec::new();
    let mut add = |source: &'static str, reference: String| {
        let reference = reference.trim();
        if reference.is_empty() {
            return;
        }
        let reference = if is_absolute(reference)
            || reference.starts_with("/assets/romm/")
            || reference.starts_with("/api/screenshots/")
        {
            reference.to_string()
        } else {
            format!(
                "/assets/romm/resources/{}",
                reference.trim_start_matches('/')
            )
        };
        if !out.iter().any(|(_, seen)| *seen == reference) {
            out.push((source, reference));
        }
    };
    let rows = |key: &str| -> &[Value] {
        rom.get(key)
            .and_then(Value::as_array)
            .map(Vec::as_slice)
            .unwrap_or_default()
    };
    let truthy = |value: Option<&Value>| value.is_some_and(crate::domain::config::truthy);
    for slot in ["hero", "fanart"] {
        let item = rows("resolved_artwork").iter().find(|item| {
            item.is_object()
                && !truthy(item.get("is_video"))
                && or_empty(item.get("slot")).to_lowercase() == slot
        });
        if let Some(item) = item {
            add(slot, or_empty(item.get("url")));
        }
    }
    if let Some(scraped) = rom.get("ss_metadata").filter(|value| value.is_object()) {
        add("fanart", or_empty(scraped.get("fanart_path")));
        let url = or_empty(scraped.get("fanart_url"));
        if is_absolute(url.trim()) {
            add("fanart", url);
        }
    }
    for key in ["merged_screenshots", "screenshots"] {
        let shot = rows(key)
            .iter()
            .filter_map(|shot| shot.get("path").unwrap_or(shot).as_str())
            .find(|path| !path.trim().is_empty());
        if let Some(path) = shot {
            add("screenshot", path.to_string());
        }
    }
    let has_id = |shot: &&Value| truthy(shot.get("id"));
    let user = if rom.get("all_user_screenshots").is_some_and(Value::is_array) {
        rows("all_user_screenshots").iter().find(has_id)
    } else {
        rows("user_screenshots")
            .iter()
            .filter(|shot| shot.get("is_gallery").is_none_or(|flag| truthy(Some(flag))))
            .find(has_id)
    };
    if let Some(shot) = user {
        let id = int_of(shot.get("id"));
        add("screenshot", format!("/api/screenshots/{id}/content"));
    }
    out
}

fn platform_logo(core: &CoreState, platform_id: i64) -> Answer {
    const CACHE: &str = "max-age=604800";
    let server = server_id(core)?;
    let file = CacheFile::new(core, "logos", &server, &platform_id.to_string());
    if let Some(reply) = file.read("image/png", CACHE) {
        return Ok(reply);
    }
    let reference = platforms(core)?
        .iter()
        .find(|platform| int_of(platform.get("id")) == platform_id)
        .map(|platform| or_empty(platform.get("url_logo")))
        .filter(|reference| !reference.is_empty())
        .ok_or_else(|| CommandError::new(404, "This platform has no logo."))?;
    let (declared, data) = if is_absolute(&reference) {
        fetch_absolute(&reference, LOGO_LIMIT)?
    } else {
        fetch(
            &active_client(core.status.config())?,
            &reference,
            20,
            LOGO_LIMIT,
        )?
    };
    let content_type = image_type(&data, &declared);
    if data.len() as u64 > LOGO_LIMIT || !content_type.starts_with("image/") {
        return Err(CommandError::new(
            502,
            "That platform logo is not a picture.",
        ));
    }
    let (content_type, data) = match super::logo::tile(&data) {
        Some(tile) => ("image/png".to_string(), tile),
        None => (content_type, data),
    };
    file.write(&data, &json!({"type": content_type}));
    Ok(Reply::bytes(&content_type, CACHE, data))
}

fn hero(core: &CoreState, rom_id: i64) -> Answer {
    const CACHE: &str = "private, max-age=86400";
    let server = server_id(core)?;
    let client = active_client(core.status.config())?;
    let candidates = hero_candidates(&fetch_detail_rom(core, &client, rom_id)?);
    if candidates.is_empty() {
        return Err(CommandError::new(404, "This game has no banner artwork."));
    }
    for (source, reference) in candidates {
        let digest: String = Sha256::digest(reference.as_bytes())[..10]
            .iter()
            .map(|byte| format!("{byte:02x}"))
            .collect();
        let file = CacheFile::new(core, "heroes", &server, &format!("{rom_id}-{digest}"));
        if let Some(reply) = file.read("image/jpeg", CACHE) {
            return Ok(reply);
        }
        let fetched = if is_absolute(&reference) {
            fetch_absolute(&reference, HERO_LIMIT)
        } else {
            fetch(&client, &reference, 30, HERO_LIMIT)
        };
        let Ok((declared, data)) = fetched else {
            continue;
        };
        let content_type = image_type(&data, &declared);
        if data.is_empty() || data.len() as u64 > HERO_LIMIT || !content_type.starts_with("image/")
        {
            continue;
        }
        file.write(&data, &json!({"type": content_type, "source": source}));
        forget_other_heroes(&file, rom_id);
        return Ok(Reply::bytes(&content_type, CACHE, data));
    }
    Err(CommandError::new(
        502,
        "That game's banner artwork could not be loaded.",
    ))
}

/// The banner this one replaced would never be read again.
fn forget_other_heroes(current: &CacheFile, rom_id: i64) {
    let Some(entries) = current
        .path
        .parent()
        .and_then(|dir| std::fs::read_dir(dir).ok())
    else {
        return;
    };
    let prefix = format!("{rom_id}-");
    let keep = [current.path.clone(), current.meta()];
    for entry in entries.flatten() {
        let name = entry.file_name().to_string_lossy().into_owned();
        if name.starts_with(&prefix)
            && (name.ends_with(".img") || name.ends_with(".img.json"))
            && !keep.contains(&entry.path())
        {
            let _ = std::fs::remove_file(entry.path());
        }
    }
}

fn badge(core: &CoreState, rom_id: i64, badge_id: i64, lock: bool) -> Answer {
    const CACHE: &str = "max-age=604800";
    let server = server_id(core)?;
    let suffix = if lock { "-lock" } else { "" };
    let file = CacheFile::new(
        core,
        "badges",
        &server,
        &format!("{rom_id}-{badge_id}{suffix}"),
    );
    if let Some(reply) = file.read("image/png", CACHE) {
        return Ok(reply);
    }
    let payload = rom_achievements_from(core, rom_id, false)?;
    let row = payload
        .get("achievements")
        .and_then(Value::as_array)
        .and_then(|rows| rows.iter().find(|row| int_of(row.get("ra_id")) == badge_id))
        .ok_or_else(|| CommandError::new(404, "That game has no such achievement."))?;
    let (path_key, url_key) = if lock {
        ("badge_path_lock", "badge_url_lock")
    } else {
        ("badge_path", "badge_url")
    };
    let relative = or_empty(row.get(path_key));
    let url = or_empty(row.get(url_key));
    let (declared, data) = if !relative.is_empty() {
        let client = active_client(core.status.config())?;
        fetch(&client, &relative, 30, BADGE_LIMIT)?
    } else if !url.is_empty() {
        fetch_absolute(&url, BADGE_LIMIT).map_err(|error| {
            CommandError::new(
                502,
                format!("That badge could not be fetched: {}", error.error),
            )
        })?
    } else {
        return Err(CommandError::new(404, "That achievement has no badge."));
    };
    if data.len() as u64 > BADGE_LIMIT {
        return Err(CommandError::new(
            502,
            "That badge is larger than RomMArcade will cache.",
        ));
    }
    let declared = if declared.is_empty() {
        "image/png"
    } else {
        &declared
    };
    let content_type = image_type(&data, declared);
    file.write(&data, &json!({"type": content_type}));
    Ok(Reply::bytes(&content_type, CACHE, data))
}

fn platform_icon(core: &CoreState, key: &str, alt: &str) -> Answer {
    const CACHE: &str = "public, max-age=604800";
    let server = server_id(core)?;
    let alt = alt.trim().to_lowercase();
    let alt = if icon_name(&alt) { alt.as_str() } else { "" };
    let name = format!("{key}--{}", if alt.is_empty() { "none" } else { alt });
    let file = CacheFile::new(core, "platform-icons", &server, &name);
    if let Some(reply) = file.read("image/svg+xml", CACHE) {
        return Ok(reply);
    }
    let mut names = vec![key];
    if !alt.is_empty() && alt != key {
        names.push(alt);
    }
    let mut files: Vec<String> = names.iter().map(|name| format!("{name}.svg")).collect();
    files.extend(names.iter().map(|name| format!("{name}.ico")));
    files.push("default.svg".to_string());
    let client = active_client(core.status.config())?;
    for name in files {
        let path = format!("/assets/platforms/{}", quote_segment(&name));
        let Ok((declared, mut data)) = fetch(&client, &path, 15, ICON_LIMIT) else {
            continue;
        };
        if data.is_empty() {
            continue;
        }
        data.truncate(ICON_LIMIT as usize);
        let declared = declared.to_lowercase();
        let content_type = if declared.starts_with("image/") {
            declared.split(';').next().unwrap_or_default()
        } else if name.ends_with(".svg") {
            "image/svg+xml"
        } else {
            "image/x-icon"
        };
        file.write(&data, &json!({"type": content_type}));
        return Ok(Reply::bytes(content_type, CACHE, data));
    }
    Err(CommandError::new(
        404,
        "RomM has no icon for that platform.",
    ))
}

fn screenshot(core: &CoreState, shot_id: i64) -> Answer {
    server_id(core)?;
    let client = active_client(core.status.config())?;
    let path = format!("/api/screenshots/{shot_id}/content");
    let (declared, data) = fetch(&client, &path, 30, SCREENSHOT_LIMIT)?;
    if data.len() as u64 > SCREENSHOT_LIMIT {
        return Err(CommandError::new(
            502,
            "That save-state screenshot is larger than RomMArcade will serve.",
        ));
    }
    let declared = if declared.is_empty() {
        "image/png"
    } else {
        &declared
    };
    let content_type = image_type(&data, declared);
    if !content_type.starts_with("image/") {
        return Err(CommandError::new(
            502,
            "RomM did not answer with an image for that save-state screenshot.",
        ));
    }
    Ok(Reply::bytes(&content_type, "private, max-age=86400", data))
}

// -- collections ------------------------------------------------------------

fn collection_cover(
    core: &CoreState,
    collection_id: i64,
    index: Option<usize>,
    smart: bool,
) -> Answer {
    let part = index.map_or("own".to_string(), |index| index.to_string());
    let kind = if smart { "smart" } else { "plain" };
    let name = format!("{collection_id}-{part}-{kind}");
    cached_collection_cover(
        core,
        &name,
        index,
        kind,
        &collection_id.to_string(),
        |client| {
            if smart {
                client.smart_collections()
            } else {
                client.collections()
            }
        },
    )
}

fn virtual_cover(core: &CoreState, ident: &str, index: Option<usize>, kind: &str) -> Answer {
    let kind = if kind.is_empty() {
        VIRTUAL_KINDS[0]
    } else {
        kind
    };
    let part = index.map_or("own".to_string(), |index| index.to_string());
    let name = format!("virtual-{ident}-{part}");
    cached_collection_cover(core, &name, index, "virtual", ident, |client| {
        client.virtual_collections(kind)
    })
}

/// A collection's picture.  The page's list said where it is; only a picture
/// asked for without one makes `list` read it, once for all that wait.
fn cached_collection_cover(
    core: &CoreState,
    name: &str,
    index: Option<usize>,
    kind: &str,
    ident: &str,
    list: impl FnOnce(&RomMClient) -> Result<Vec<Value>, RomMError>,
) -> Answer {
    const CACHE: &str = "max-age=86400";
    static LISTING: Mutex<()> = Mutex::new(());
    let server = server_id(core)?;
    // A virtual collection's id is long base64: hashed, it is a plain file name.
    // (Python used SHA-1 here; its old files are simply not found again.)
    let name: String = Sha256::digest(name.as_bytes())[..20]
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect();
    let file = CacheFile::new(core, "collection-covers", &server, &name);
    if let Some(reply) = file.read("image/png", CACHE) {
        return Ok(reply);
    }
    let client = active_client(core.status.config())?;
    let key = art_key(&server, kind, ident);
    let mut art = remembered_art(core, &key);
    if art.is_none() {
        let _one = LISTING.lock().unwrap_or_else(PoisonError::into_inner);
        art = remembered_art(core, &key);
        if art.is_none() {
            let rows = list(&client).map_err(CommandError::from_romm)?;
            remember_art(core, &server, kind, &rows);
            art = remembered_art(core, &key);
        }
    }
    let row = art.ok_or_else(|| CommandError::new(404, "No such collection."))?;
    let relative = match index {
        None => first_text(&row, &["path_cover_small", "path_cover_large", "url_cover"]),
        Some(index) => row
            .get("path_covers_small")
            .and_then(|covers| covers.get(index))
            .map(|cover| or_empty(Some(cover)))
            .unwrap_or_default(),
    };
    let relative = path_of(&relative);
    if relative.is_empty() {
        return Err(CommandError::new(404, "That collection has no cover art."));
    }
    let (declared, data) = fetch(&client, &relative, 30, COVER_LIMIT)?;
    if data.len() as u64 > COVER_LIMIT {
        return Err(CommandError::new(
            502,
            "That cover is larger than RomMArcade will cache.",
        ));
    }
    let content_type = image_type(&data, &declared);
    file.write(&data, &json!({"type": content_type}));
    Ok(Reply::bytes(&content_type, CACHE, data))
}

// -- documents --------------------------------------------------------------

/// The type a document is shown as.  Uploaded HTML is shown as text: media
/// documents never run scripts in this origin.
fn document_type(kind: &str, declared: &str, data: &[u8]) -> String {
    match kind {
        "pdf" => "application/pdf".to_string(),
        "md" => "text/markdown; charset=utf-8".to_string(),
        "text" => "text/plain; charset=utf-8".to_string(),
        "image" => image_type(
            data,
            if declared.is_empty() {
                "image/png"
            } else {
                declared
            },
        ),
        _ => "application/octet-stream".to_string(),
    }
}

fn document_reply(client: &RomMClient, path: &str, seconds: u64, kind: &str, name: &str) -> Answer {
    let (declared, data) = fetch(client, path, seconds, MEDIA_LIMIT)?;
    if data.len() as u64 > MEDIA_LIMIT {
        return Err(CommandError::new(
            502,
            "That media file is larger than RomMArcade will serve.",
        ));
    }
    let content_type = document_type(kind, &declared, &data);
    let mut reply = Reply::bytes(&content_type, "private, max-age=300", data);
    let ascii: String = name
        .chars()
        .map(|ch| match ch {
            '"' => '_',
            ch if ch.is_ascii() => ch,
            _ => '?',
        })
        .collect();
    let disposition = if ascii.is_empty() {
        "inline".to_string()
    } else {
        format!("inline; filename=\"{ascii}\"")
    };
    reply.headers.push(("Content-Disposition", disposition));
    Ok(reply)
}

/// The game's media payload, the list every document request is checked against.
fn media_of(core: &CoreState, rom_id: i64) -> Result<Value, CommandError> {
    Ok(rom_media_from(core, rom_id, false)?["media"].take())
}

fn entries<'a>(media: &'a Value, pointer: &str) -> impl Iterator<Item = &'a Value> {
    media
        .pointer(pointer)
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
}

fn text_or(value: Option<&Value>, default: &str) -> String {
    let text = or_empty(value);
    if text.is_empty() {
        default.to_string()
    } else {
        text
    }
}

fn manual(core: &CoreState, rom_id: i64) -> Answer {
    let media = media_of(core, rom_id)?;
    let item = entries(&media, "/manual/items")
        .find(|item| item.get("scraped") == Some(&json!(true)))
        .ok_or_else(|| CommandError::new(404, "This game has no scraped manual."))?;
    let path = or_empty(item.get("path"));
    if path.is_empty() {
        return Err(CommandError::new(
            404,
            "RomM does not say where that manual is stored.",
        ));
    }
    let path = if path.starts_with('/') {
        path
    } else {
        format!("/assets/romm/resources/{path}")
    };
    document_reply(
        &active_client(core.status.config())?,
        &path,
        120,
        &text_or(item.get("kind"), "pdf"),
        &text_or(item.get("file_name"), "manual.pdf"),
    )
}

fn document(core: &CoreState, rom_id: i64, file_id: i64) -> Answer {
    let media = media_of(core, rom_id)?;
    let item = entries(&media, "/manual/items")
        .chain(entries(&media, "/walkthroughs"))
        .chain(entries(&media, "/screenshots/files"))
        .find(|item| int_of(item.get("file_id")) == file_id)
        .ok_or_else(|| CommandError::new(404, "That media file is not part of this game."))?;
    let name = or_empty(item.get("file_name"));
    document_reply(
        &active_client(core.status.config())?,
        // RomM serves a file row's bytes under the file id, not the game's.
        &format!("/api/roms/{file_id}/files/content/{}", quote_segment(&name)),
        180,
        &text_or(item.get("kind"), "file"),
        if name.is_empty() { "document" } else { &name },
    )
}

fn asset(core: &CoreState, rom_id: i64, path: &str) -> Answer {
    if !crate::domain::media::is_media_asset_path(path) {
        return Err(CommandError::new(
            400,
            "That URL is not a RomM media asset.",
        ));
    }
    let media = media_of(core, rom_id)?;
    if !entries(&media, "/screenshots/scraped").any(|shot| or_empty(shot.get("path")) == path) {
        return Err(CommandError::new(
            404,
            "That screenshot is not part of this game.",
        ));
    }
    document_reply(
        &active_client(core.status.config())?,
        path,
        60,
        "image",
        path.rsplit('/').next().unwrap_or(""),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::commands::core::tests::{core_for, temp_dir};
    use std::collections::HashMap;
    use std::io::{BufRead, BufReader, Write};
    use std::net::TcpListener;
    use std::sync::{Arc, Mutex};

    const JPEG: &[u8] = b"\xff\xd8\xffjpeg";
    const PNG: &[u8] = b"\x89PNG\r\n\x1a\npng";

    /// A RomM that answers by path and records what it was asked.
    fn romm(answers: &[(&str, &str, &[u8])]) -> (String, Arc<Mutex<Vec<String>>>) {
        let answers: HashMap<String, (String, Vec<u8>)> = answers
            .iter()
            .map(|(path, kind, body)| (path.to_string(), (kind.to_string(), body.to_vec())))
            .collect();
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("http://{}", listener.local_addr().unwrap());
        let seen = Arc::new(Mutex::new(Vec::new()));
        let log = seen.clone();
        std::thread::spawn(move || {
            for mut stream in listener.incoming().flatten() {
                let mut reader = BufReader::new(stream.try_clone().unwrap());
                let mut path = String::new();
                loop {
                    let mut line = String::new();
                    if reader.read_line(&mut line).unwrap_or(0) == 0 || line == "\r\n" {
                        break;
                    }
                    if path.is_empty() {
                        path = line.split(' ').nth(1).unwrap_or("").to_string();
                    }
                }
                let (status, kind, body) = match answers.get(&path) {
                    Some((kind, body)) => ("200 OK", kind.as_str(), body.as_slice()),
                    None => ("404 Not Found", "application/json", &b"{}"[..]),
                };
                log.lock().unwrap().push(path);
                let head = format!(
                    "HTTP/1.1 {status}\r\nContent-Type: {kind}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                    body.len()
                );
                let _ = stream.write_all(&[head.as_bytes(), body].concat());
            }
        });
        (url, seen)
    }

    #[derive(Debug)]
    struct Got {
        status: u16,
        headers: Vec<(&'static str, String)>,
        body: Vec<u8>,
    }

    fn get(core: &CoreState, target: &str) -> Got {
        get_range(core, target, "")
    }

    fn get_range(core: &CoreState, target: &str, range: &str) -> Got {
        let (path, query) = target.split_once('?').unwrap_or((target, ""));
        let request = Request {
            method: "GET".to_string(),
            path: path.to_string(),
            query: super::super::parse_query(query),
            headers: vec![("Range".to_string(), range.to_string())],
        };
        let reply = route(core, &request)
            .expect("the route is owned here")
            .unwrap_or_else(Reply::from);
        let body = match reply.body {
            Body::Bytes(bytes) => bytes,
            Body::Stream(mut stream, _) => {
                let mut bytes = Vec::new();
                stream.read_to_end(&mut bytes).unwrap();
                bytes
            }
        };
        Got {
            status: reply.status,
            headers: reply.headers,
            body,
        }
    }

    fn header<'a>(reply: &'a Got, name: &str) -> &'a str {
        reply
            .headers
            .iter()
            .find(|(key, _)| *key == name)
            .map(|(_, value)| value.as_str())
            .unwrap_or("")
    }

    fn rom() -> Value {
        json!({
            "id": 7, "name": "Game", "fs_name": "game.zip", "platform_slug": "nes",
            "path_cover_large": "/assets/romm/resources/big.png?ts=2026-01-01 10:00:00",
            "has_manual": true, "path_manual": "roms/1/7/manual/7.pdf",
            "merged_screenshots": ["/assets/romm/resources/shot.png"],
            "files": [
                {"id": 70, "file_name": "game.zip", "is_top_level": true, "category": "game"},
                {"id": 71, "file_name": "guide é.html", "category": "walkthrough"}
            ],
            "ss_metadata": {"fanart_path": "roms/1/7/fanart.jpg"}
        })
    }

    #[test]
    fn a_cover_is_typed_by_its_bytes_and_cached_for_the_next_run() {
        let (url, seen) = romm(&[
            (
                "/api/roms/7",
                "application/json",
                rom().to_string().as_bytes(),
            ),
            (
                "/assets/romm/resources/big.png?ts=2026-01-01%2010:00:00",
                "image/png",
                JPEG,
            ),
        ]);
        let dir = temp_dir("front-cover");
        let core = core_for(&dir, &url);
        let first = get(&core, "/api/cover/7?size=small");
        assert_eq!(first.status, 200, "{first:?} {seen:?}");
        assert_eq!(first.body, JPEG);
        assert_eq!(header(&first, "Content-Type"), "image/jpeg");
        assert_eq!(header(&first, "Cache-Control"), "max-age=86400");
        // The file names are Python's, so either half finds the other's.
        let stored = dir.join("cache/covers/srv1/srv1-7-small.img");
        assert_eq!(std::fs::read(&stored).unwrap(), JPEG);
        let asked = seen.lock().unwrap().len();
        assert_eq!(get(&core, "/api/cover/7?size=small").body, JPEG);
        assert_eq!(seen.lock().unwrap().len(), asked, "served from the cache");
    }

    #[test]
    fn a_hero_falls_through_to_the_next_candidate() {
        let (url, _) = romm(&[
            (
                "/api/roms/7",
                "application/json",
                rom().to_string().as_bytes(),
            ),
            // The fanart answers a page instead of a picture.
            (
                "/assets/romm/resources/roms/1/7/fanart.jpg",
                "text/html",
                b"<p>",
            ),
            ("/assets/romm/resources/shot.png", "image/png", PNG),
        ]);
        let dir = temp_dir("front-hero");
        let core = core_for(&dir, &url);
        let folder = dir.join("cache/heroes/srv1");
        std::fs::create_dir_all(&folder).unwrap();
        std::fs::write(folder.join("7-old.img"), b"x").unwrap();
        std::fs::write(folder.join("71-other.img"), b"x").unwrap();
        let reply = get(&core, "/api/hero/7");
        assert_eq!((reply.status, reply.body.as_slice()), (200, PNG));
        assert_eq!(header(&reply, "Cache-Control"), "private, max-age=86400");
        assert!(!folder.join("7-old.img").exists());
        assert!(folder.join("71-other.img").exists());
    }

    #[test]
    fn hero_candidates_keep_the_python_order() {
        let row = json!({
            "resolved_artwork": [
                {"slot": "fanart", "url": "https://art/f.jpg"},
                {"slot": "hero", "url": "h.mp4", "is_video": true},
                {"slot": "hero", "url": "h.jpg"}
            ],
            "ss_metadata": {"fanart_path": "/f2.jpg", "fanart_url": "https://art/f.jpg"},
            "merged_screenshots": [{"path": ""}, {"path": "/assets/romm/s.png"}],
            "user_screenshots": [{"id": 3, "is_gallery": false}, {"id": 4}]
        });
        let found: Vec<String> = hero_candidates(&row)
            .into_iter()
            .map(|(source, reference)| format!("{source} {reference}"))
            .collect();
        assert_eq!(
            found,
            [
                "hero /assets/romm/resources/h.jpg",
                "fanart https://art/f.jpg",
                "fanart /assets/romm/resources/f2.jpg",
                "screenshot /assets/romm/s.png",
                "screenshot /api/screenshots/4/content",
            ]
        );
    }

    #[test]
    fn documents_are_checked_against_the_game_and_never_served_as_html() {
        let (url, _) = romm(&[
            (
                "/api/roms/7",
                "application/json",
                rom().to_string().as_bytes(),
            ),
            (
                "/assets/romm/resources/roms/1/7/manual/7.pdf",
                "text/html",
                b"%PDF-1",
            ),
            (
                "/api/roms/71/files/content/guide%20%C3%A9.html",
                "text/html",
                b"<script>",
            ),
            ("/assets/romm/resources/shot.png", "image/png", PNG),
        ]);
        let core = core_for(&temp_dir("front-docs"), &url);
        let manual = get(&core, "/api/media/7/manual");
        assert_eq!(header(&manual, "Content-Type"), "application/pdf");
        assert_eq!(
            header(&manual, "Content-Disposition"),
            "inline; filename=\"7.pdf\""
        );
        let guide = get(&core, "/api/media/7/doc/71");
        assert_eq!(header(&guide, "Content-Type"), "text/plain; charset=utf-8");
        assert_eq!(
            header(&guide, "Content-Disposition"),
            "inline; filename=\"guide ?.html\""
        );
        // The ROM itself is not a document.
        assert_eq!(get(&core, "/api/media/7/doc/70").status, 404);
        let shot = "/api/media/7/asset?path=%2Fassets%2Fromm%2Fresources%2Fshot.png";
        assert_eq!(get(&core, shot).body, PNG);
        for (path, status) in [
            ("/assets/romm/resources/other.png", 404),
            ("/assets/romm/../../api/users", 400),
            ("/api/users/me", 400),
        ] {
            let reply = get(&core, &format!("/api/media/7/asset?path={path}"));
            assert_eq!(reply.status, status, "{path}");
        }
    }

    #[test]
    fn badges_icons_screenshots_and_collection_covers() {
        let game = json!({
            "id": 7, "fs_name": "game.zip", "ra_id": 5,
            "files": [{"id": 70, "file_name": "game.zip", "is_top_level": true}],
            "merged_ra_metadata": {"achievements": [
                {"ra_id": 9, "badge_path": "/b/9.png", "badge_path_lock": "/b/9l.png"}
            ]}
        });
        let rows = json!([
            {"id": 3, "path_covers_small": ["/c/0.png", "/c/1.png"], "path_cover_small": ""}
        ]);
        let virtuals = json!([{"id": "YWJj==", "path_covers_small": ["/c/1.png"]}]);
        let (url, seen) = romm(&[
            (
                "/api/roms/7",
                "application/json",
                game.to_string().as_bytes(),
            ),
            ("/api/users/me", "application/json", b"{}"),
            ("/b/9l.png", "image/png", PNG),
            (
                "/assets/platforms/nes.ico",
                "application/octet-stream",
                b"ico",
            ),
            ("/api/screenshots/4/content", "image/png", PNG),
            ("/api/screenshots/5/content", "text/html", b"<p>"),
            (
                "/api/collections",
                "application/json",
                rows.to_string().as_bytes(),
            ),
            ("/c/1.png", "image/png", PNG),
            (
                "/api/collections/virtual?type=genre",
                "application/json",
                virtuals.to_string().as_bytes(),
            ),
        ]);
        let dir = temp_dir("front-misc");
        let core = core_for(&dir, &url);
        assert_eq!(get(&core, "/api/badge/7/9?lock=1").body, PNG);
        assert!(dir.join("cache/badges/srv1/7-9-lock.img.json").exists());
        assert_eq!(get(&core, "/api/badge/7/8").status, 404);
        let icon = get(&core, "/api/platform-icon/famicom?alt=NES");
        assert_eq!(header(&icon, "Content-Type"), "image/x-icon");
        assert!(dir
            .join("cache/platform-icons/srv1/famicom--nes.img")
            .exists());
        assert_eq!(get(&core, "/api/screenshot/4").body, PNG);
        assert_eq!(get(&core, "/api/state-screenshot/5").status, 502);
        assert_eq!(get(&core, "/api/collections/3/cover/1").body, PNG);
        assert_eq!(get(&core, "/api/collections/3/cover").status, 404);
        assert_eq!(get(&core, "/api/collections/8/cover").status, 404);
        let cover = "/api/collections/virtual/cover?id=YWJj%3D%3D&index=0&type=genre";
        assert_eq!(get(&core, cover).body, PNG);
        // The list is read once, however many of its pictures are asked for.
        let again = "/api/collections/virtual/cover?id=YWJj%3D%3D&index=1&type=genre";
        assert_eq!(get(&core, again).status, 404);
        let seen = seen.lock().unwrap();
        let listed = seen.iter().filter(|path| path.contains("/virtual?"));
        assert_eq!(listed.count(), 1);
    }

    #[test]
    fn other_paths_belong_to_somebody_else() {
        let core = core_for(&temp_dir("front-none"), "http://127.0.0.1:1");
        for path in [
            "/api/cover/x",
            "/api/cover/7/8",
            "/api/platform-icon/..",
            "/api/collections/3",
            "/api/roms/7",
        ] {
            let request = Request {
                method: "GET".to_string(),
                path: path.to_string(),
                query: Vec::new(),
                headers: Vec::new(),
            };
            assert!(route(&core, &request).is_none(), "{path}");
        }
    }

    #[test]
    fn a_listed_track_streams_with_its_range_and_caches_its_cover() {
        use crate::commands::music::music_track_page_from;
        use crate::front::tests::read_whole;

        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("http://{}", listener.local_addr().unwrap());
        let seen = Arc::new(Mutex::new(Vec::new()));
        let log = seen.clone();
        std::thread::spawn(move || {
            for mut stream in listener.incoming().flatten() {
                let mut reader = BufReader::new(stream.try_clone().unwrap());
                let Some((head, _)) = read_whole(&mut reader) else {
                    continue;
                };
                let list =
                    br#"{"items":[{"rom_file_id":5,"stream_url":"/s/5","cover_url":"/c/5"}]}"#;
                let (status, body): (&str, &[u8]) = if head.contains("/tracks") {
                    ("200 OK", list)
                } else if head.contains("/c/5") {
                    ("200 OK", PNG)
                } else {
                    (
                        "206 Partial\r\nContent-Range: bytes 2-5/9\r\nContent-Type: audio/flac",
                        b"\x00\xffok",
                    )
                };
                log.lock().unwrap().push(head);
                let head = format!(
                    "HTTP/1.1 {status}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                    body.len()
                );
                let _ = stream.write_all(&[head.as_bytes(), body].concat());
            }
        });
        let core = core_for(&temp_dir("media-music"), &url);
        assert_eq!(get(&core, "/api/music/stream/5").status, 404);
        assert_eq!(get(&core, "/api/music/cover/5").status, 404);
        music_track_page_from(&core, "tracks", &json!({})).unwrap();

        let part = get_range(&core, "/api/music/stream/5", "bytes=2-5");
        assert_eq!(part.status, 206);
        assert_eq!(part.body, b"\x00\xffok");
        assert_eq!(header(&part, "Content-Range"), "bytes 2-5/9");
        assert_eq!(header(&part, "Content-Type"), "audio/flac");
        assert_eq!(header(&part, "Accept-Ranges"), "bytes");

        for _ in 0..2 {
            let cover = get(&core, "/api/music/cover/5");
            assert_eq!(header(&cover, "Content-Type"), "image/png");
            assert_eq!(cover.body, PNG);
        }
        assert_eq!(seen.lock().unwrap().len(), 3, "the cover was fetched once");
    }
    #[test]
    fn a_games_video_is_romms_pick_in_a_format_the_page_plays() {
        let of = |rom: Value| video_of(&rom).map(|(path, kind)| (path, kind.to_string()));
        let at = |path: &str, kind: &str| Some((path.to_string(), kind.to_string()));
        assert_eq!(
            of(
                json!({"path_video": "roms/1/7/video/video.mp4", "ss_metadata": {"video_path": "x.mp4"}})
            ),
            at(
                "/assets/romm/resources/roms/1/7/video/video.mp4",
                "video/mp4"
            )
        );
        assert_eq!(
            of(json!({"ss_metadata": {"video_path": null, "video_normalized_path": "n.WEBM"}})),
            at("/assets/romm/resources/n.WEBM", "video/webm")
        );
        assert_eq!(of(json!({"path_video": "old.avi"})), None);
        assert_eq!(of(json!({"path_video": "../../secret.mp4"})), None);
        assert_eq!(of(json!({"path_video": "/api/users/1.mp4"})), None);
        assert_eq!(of(json!({"path_video": null, "ss_metadata": null})), None);
    }

    #[test]
    fn a_video_streams_and_romm_is_asked_once_where_it_is() {
        let mut game = rom();
        game["path_video"] = json!("roms/1/7/video/video.mp4");
        let detail = serde_json::to_vec(&game).unwrap();
        let mut plain = rom();
        plain["id"] = json!(8);
        let plain = serde_json::to_vec(&plain).unwrap();
        let (url, seen) = romm(&[
            ("/api/roms/7", "application/json", &detail),
            ("/api/roms/8", "application/json", &plain),
            (
                "/assets/romm/resources/roms/1/7/video/video.mp4",
                "video/mp4",
                b"moving",
            ),
        ]);
        let core = core_for(&temp_dir("media-video"), &url);
        for _ in 0..2 {
            let got = get(&core, "/api/video/7");
            assert_eq!((got.status, got.body.as_slice()), (200, &b"moving"[..]));
            assert_eq!(header(&got, "Content-Type"), "video/mp4");
            assert_eq!(header(&got, "Accept-Ranges"), "bytes");
        }
        let asked = seen.lock().unwrap().clone();
        assert_eq!(
            asked.iter().filter(|path| *path == "/api/roms/7").count(),
            1
        );
        assert_eq!(get(&core, "/api/video/8").status, 404);
    }
}
