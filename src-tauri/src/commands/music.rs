//! Jukebox track lists and per-game soundtracks (`rommarcade/server.py`).
//!
//! The stream and cover routes are by file id, but only a listing says where
//! RomM keeps each file, so every listing here fills the index they read.

use std::collections::{BTreeMap, HashMap};
use std::io::Read;
use std::sync::{Arc, Mutex, MutexGuard, PoisonError};
use std::time::Duration;

use serde_json::{json, Map, Value};

use super::core::{
    active_client, active_server_id, fetch_detail_rom, int_of, or_empty, soundtrack_body,
    CommandError, CoreState, SOUNDTRACK_LIMIT,
};
use crate::domain::audiotags;
use crate::domain::config::{py_string, truthy};
use crate::domain::library::release_year;
use crate::domain::music::{self, Source};
use crate::domain::romm::{RomMClient, RomMError};

/// A long browsing session must not grow without bound; the next listing
/// fills whatever it needs again.
const INDEX_LIMIT: usize = 40_000;

#[derive(Default)]
pub struct MusicState {
    /// By server and file id: two servers number their files alike.
    index: Mutex<HashMap<(String, i64), Source>>,
    /// Whether each server's token was last allowed to write soundtracks.
    writable: Mutex<HashMap<String, bool>>,
}

fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

impl MusicState {
    fn remember(&self, server: &str, sources: Vec<(i64, Source)>) {
        let mut index = lock(&self.index);
        if index.len() + sources.len() > INDEX_LIMIT {
            index.clear();
        }
        for (id, source) in sources.into_iter().filter(|(id, _)| *id != 0) {
            index.insert((server.to_string(), id), source);
        }
    }

    fn forget(&self, server: &str, id: i64) {
        lock(&self.index).remove(&(server.to_string(), id));
    }

    pub fn source(&self, server: &str, id: i64) -> Option<Source> {
        lock(&self.index).get(&(server.to_string(), id)).cloned()
    }
}

/// 404 stays 404; anything else RomM says is a failure of the server behind us.
fn gateway(error: RomMError) -> CommandError {
    CommandError::new(if error.status == 404 { 404 } else { 502 }, error.message)
}

/// `GET /api/music/{tracks|favorites|playlists/N/tracks}`.
pub fn music_track_page_from(
    core: &CoreState,
    source: &str,
    params: &Value,
) -> Result<Value, CommandError> {
    let server = active_server_id(core.status.config());
    let client = active_client(core.status.config())?;
    let raw = client
        .music_track_page(source, &music::music_params(params))
        .map_err(gateway)?;
    let (page, sources) = music::track_page(&raw);
    core.music.remember(&server, sources);
    Ok(page)
}

/// `GET /api/roms/{id}/soundtracks`: one game's files with the tags RomM read.
pub fn rom_soundtracks_from(core: &CoreState, rom_id: i64) -> Result<Value, CommandError> {
    let server = active_server_id(core.status.config());
    let rows = active_client(core.status.config())?
        .rom_soundtracks(rom_id)
        .map_err(gateway)?;
    let (files, sources): (Vec<Value>, Vec<Source>) =
        rows.iter().map(music::soundtrack_file).unzip();
    let ids = files.iter().map(|file| int_of(file.get("file_id")));
    core.music
        .remember(&server, ids.zip(sources).collect::<Vec<_>>());
    let can_write = lock(&core.music.writable).get(&server).copied();
    let bytes: i64 = files.iter().map(|file| int_of(file.get("size"))).sum();
    let mut out = json!({
        "rom_id": rom_id,
        "count": files.len(),
        "files": files,
        "bytes": bytes,
        "folder": "soundtrack/",
        "can_write": can_write,
    });
    if can_write == Some(false) {
        out["reason"] = json!(
            "RomM only lets a token with roms.write add or remove soundtrack files. Pair RomMArcade again (Settings → Server → Pair) to write them here; the jukebox still plays what is already there."
        );
    }
    Ok(out)
}

/// Record what RomM said about this token's right to write soundtracks.
fn writable(core: &CoreState, allowed: bool) {
    let server = active_server_id(core.status.config());
    lock(&core.music.writable).insert(server, allowed);
}

/// The listing after a write, with the write's own results beside it.
fn listing_with(
    core: &CoreState,
    rom_id: i64,
    extra: &[(&str, Value)],
) -> Result<Value, CommandError> {
    let mut out = rom_soundtracks_from(core, rom_id)?;
    for (key, value) in extra {
        out[*key] = value.clone();
    }
    Ok(out)
}

fn tag_number(value: Option<&Value>) -> Value {
    value.cloned().unwrap_or(Value::Null)
}

fn renamed(file_name: &str, tags: &Value) -> String {
    if or_empty(tags.get("title")).is_empty() && or_empty(tags.get("track")).is_empty() {
        return file_name.to_string();
    }
    audiotags::cleaned_name(
        file_name,
        &tag_number(tags.get("track")),
        &or_empty(tags.get("title")),
        &tag_number(tags.get("disc")),
    )
}

/// `POST /api/roms/{id}/soundtracks`: store one file, with corrected tags and
/// a clean name when the dialog asked for them.
pub fn upload_rom_soundtrack_from(
    core: &CoreState,
    rom_id: i64,
    body: &Value,
) -> Result<Value, CommandError> {
    let (mut file_name, mut content) = soundtrack_body(body)?;
    let wanted = body
        .get("tags")
        .and_then(Value::as_object)
        .filter(|tags| !tags.is_empty());
    let rename = body.get("rename").map_or(wanted.is_some(), truthy);
    // What the caller left out comes from the file itself, so setting the
    // album does not blank the artist.
    let mut tags = audiotags::read_tags(&file_name, &content);
    if let Some(wanted) = wanted {
        for key in audiotags::TEXT_FIELDS {
            let value = wanted.get(key).filter(|value| !value.is_null());
            let value = value.map(py_string).unwrap_or_default();
            if !value.trim().is_empty() {
                tags[key] = json!(value.trim());
            }
        }
        content = audiotags::write_tags(&file_name, &content, &tags);
    }
    if rename {
        file_name = renamed(&file_name, &tags);
    }
    let client = active_client(core.status.config())?;
    client
        .upload_rom_soundtrack(rom_id, &file_name, &content)
        .map_err(|error| match error.status {
            403 => {
                writable(core, false);
                CommandError::new(400, "RomM refused the upload: this client token needs the roms.write scope. Pair RomMArcade again, or add the scope to its token in RomM.")
            }
            400 | 404 | 409 | 413 | 422 => CommandError::new(409, error.message),
            _ => CommandError::new(502, error.message),
        })?;
    writable(core, true);
    // RomM reads the tags in a scan; a token without tasks.run skips that part.
    let scanned = client.scan_rom(rom_id).is_ok();
    println!("rommarcade: soundtrack: uploaded {file_name} to rom {rom_id}");
    listing_with(core, rom_id, &[("scanned", json!(scanned))])
}

/// `DELETE /api/roms/{id}/soundtracks/{file_id}`.
pub fn delete_rom_soundtrack_from(
    core: &CoreState,
    rom_id: i64,
    file_id: i64,
) -> Result<Value, CommandError> {
    active_client(core.status.config())?
        .delete_rom_soundtrack(rom_id, file_id)
        .map_err(|error| {
            if error.status == 403 {
                writable(core, false);
                return CommandError::new(
                    400,
                    "RomM refused to delete the file: this client token needs the roms.write scope.",
                );
            }
            gateway(error)
        })?;
    writable(core, true);
    core.music
        .forget(&active_server_id(core.status.config()), file_id);
    println!("rommarcade: soundtrack: deleted file {file_id} from rom {rom_id}");
    rom_soundtracks_from(core, rom_id)
}

/// The tags every file of a set gets besides its own title and number.
struct SetTags {
    album: String,
    artist: String,
    year: String,
    rename: bool,
    /// More than one disc: the disc number goes in the tags and the name.
    multiple: bool,
}

/// One file of a retag: fetch it, rewrite its tags, store it again.
fn retag_one(
    client: &RomMClient,
    rom_id: i64,
    file_id: i64,
    name: &str,
    disc: i64,
    position: usize,
    set: &SetTags,
) -> Result<Value, String> {
    let read = music::tags_from_name(name);
    let mut fields = Map::new();
    fields.insert("title".into(), json!(read.title));
    if let Some(track) = read.track {
        fields.insert("track".into(), json!(track.to_string()));
    } else if set.multiple {
        // Only a name with no number of its own falls back to the order.
        fields.insert("track".into(), json!(position.to_string()));
    }
    if set.multiple || disc > 1 {
        fields.insert("disc".into(), json!(disc.to_string()));
    } else if let Some(disc) = read.disc {
        fields.insert("disc".into(), json!(disc.to_string()));
    }
    for (key, value) in [
        ("album", &set.album),
        ("artist", &set.artist),
        ("year", &set.year),
    ] {
        if !value.is_empty() {
            fields.insert(key.into(), json!(value));
        }
    }
    let fields = Value::Object(fields);
    if audiotags::format_of(name).is_empty() {
        return Err("RomMArcade cannot rewrite this format.".into());
    }
    let mut content = Vec::new();
    client
        .open_stream(
            &music::soundtrack_content_path(file_id, name),
            Duration::from_secs(120),
            &[],
        )
        .map_err(|error| error.message)?
        .take(SOUNDTRACK_LIMIT as u64 + 1)
        .read_to_end(&mut content)
        .map_err(|error| format!("RomM stopped answering: {error}"))?;
    if content.len() > SOUNDTRACK_LIMIT {
        return Err("That file is too large to rewrite.".into());
    }
    if !audiotags::looks_like(name, &content) {
        return Err("These bytes are not the format the name says.".into());
    }
    let updated = audiotags::write_tags(name, &content, &fields);
    let target = if set.rename {
        audiotags::cleaned_name(
            name,
            &tag_number(fields.get("track")),
            &or_empty(fields.get("title")),
            &tag_number(fields.get("disc")),
        )
    } else {
        name.to_string()
    };
    if updated != content || target != name {
        client
            .upload_rom_soundtrack(rom_id, &target, &updated)
            .map_err(|error| error.message)?;
    }
    if target != name {
        // A rename is a new file in RomM; the old name must go.
        client
            .delete_rom_soundtrack(rom_id, file_id)
            .map_err(|error| error.message)?;
    }
    Ok(fields)
}

/// `POST /api/roms/{id}/soundtracks/retag`: rebuild tags from the file names.
///
/// A rip often carries the game's internal stream name as its title, and the
/// file name is the only good source.  RomM replaces a soundtrack of the same
/// name on upload, so a file is rewritten where it is rather than duplicated.
pub fn retag_rom_soundtracks_from(
    core: &CoreState,
    rom_id: i64,
    body: &Value,
) -> Result<Value, CommandError> {
    let wanted: Vec<i64> = body
        .get("file_ids")
        .and_then(Value::as_array)
        .map(|ids| ids.iter().map(|id| int_of(Some(id))).collect())
        .unwrap_or_default();
    let field = |key: &str| or_empty(body.get(key)).trim().to_string();
    let client = active_client(core.status.config())?;
    let (mut album, mut year) = (field("album"), field("year"));
    if album.is_empty() {
        let rom = fetch_detail_rom(core, &client, rom_id)?;
        album = [rom.get("name"), rom.get("fs_name")]
            .into_iter()
            .map(or_empty)
            .find(|name| !name.is_empty())
            .unwrap_or_default();
        if year.is_empty() {
            year = release_year(&rom)
                .map(|year| year.to_string())
                .unwrap_or_default();
        }
    }
    // Two discs both start at track 1, so each disc is numbered on its own, in
    // file-name order, because that is the order the rip lists.
    let listing = rom_soundtracks_from(core, rom_id)?;
    let mut discs: BTreeMap<i64, Vec<(i64, i64, String)>> = BTreeMap::new();
    for file in listing["files"].as_array().into_iter().flatten() {
        let id = int_of(file.get("file_id"));
        if wanted.is_empty() || wanted.contains(&id) {
            let name = or_empty(file.get("file_name"));
            let track = music::tags_from_name(&name)
                .track
                .filter(|track| *track > 0);
            let disc = file.get("disc").and_then(Value::as_i64).unwrap_or(1).max(1);
            discs
                .entry(disc)
                .or_default()
                .push((track.unwrap_or(999), id, name));
        }
    }
    if discs.is_empty() {
        return Err(CommandError::new(
            404,
            "This game has no soundtrack file to retag.",
        ));
    }
    let set = SetTags {
        album,
        artist: field("artist"),
        year,
        rename: body.get("rename").is_some_and(truthy),
        multiple: discs.len() > 1,
    };
    let (mut done, mut failed) = (Vec::new(), Vec::new());
    for (disc, mut files) in discs {
        files.sort_by_key(|(track, _, name)| (*track, name.to_lowercase()));
        for (at, (_, id, name)) in files.iter().enumerate() {
            match retag_one(&client, rom_id, *id, name, disc, at + 1, &set) {
                Ok(tags) => done.push(json!({"file_name": name, "tags": tags})),
                Err(reason) => failed.push(json!({"file_name": name, "reason": reason})),
            }
        }
    }
    if !done.is_empty() {
        let _ = client.scan_rom(rom_id);
    }
    println!(
        "rommarcade: soundtrack: rewrote tags on {} file(s) of rom {rom_id}, {} failed",
        done.len(),
        failed.len()
    );
    listing_with(
        core,
        rom_id,
        &[("retagged", json!(done)), ("failed", json!(failed))],
    )
}

// -- commands ---------------------------------------------------------------

type Core<'a> = tauri::State<'a, Arc<CoreState>>;

fn object(value: Option<Value>) -> Value {
    value.unwrap_or_else(|| json!({}))
}

#[tauri::command]
pub fn core_music_tracks(core: Core<'_>, params: Option<Value>) -> Result<Value, CommandError> {
    music_track_page_from(&core, "tracks", &object(params))
}

#[tauri::command]
pub fn core_music_favorites(core: Core<'_>, params: Option<Value>) -> Result<Value, CommandError> {
    music_track_page_from(&core, "favorites", &object(params))
}

#[tauri::command]
pub fn core_music_playlist_tracks(
    core: Core<'_>,
    playlist: i64,
    params: Option<Value>,
) -> Result<Value, CommandError> {
    let source = format!("playlists/{playlist}/tracks");
    music_track_page_from(&core, &source, &object(params))
}

#[tauri::command]
pub fn core_rom_soundtracks(core: Core<'_>, rom: i64) -> Result<Value, CommandError> {
    rom_soundtracks_from(&core, rom)
}

#[tauri::command]
pub fn core_rom_soundtrack_upload(
    core: Core<'_>,
    rom: i64,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    upload_rom_soundtrack_from(&core, rom, &object(body))
}

#[tauri::command]
pub fn core_rom_soundtrack_delete(
    core: Core<'_>,
    rom: i64,
    file: i64,
) -> Result<Value, CommandError> {
    delete_rom_soundtrack_from(&core, rom, file)
}

#[tauri::command]
pub fn core_rom_soundtracks_retag(
    core: Core<'_>,
    rom: i64,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    retag_rom_soundtracks_from(&core, rom, &object(body))
}

#[tauri::command]
pub fn core_player_get(core: Core<'_>) -> Value {
    json!({"player": core.player.snapshot()})
}

#[tauri::command]
pub fn core_player_update(core: Core<'_>, body: Option<Value>) -> Value {
    json!({"player": core.player.update(&object(body))})
}

#[tauri::command]
pub fn core_player_command(core: Core<'_>) -> Value {
    core.player.take_command()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::commands::core::tests::{core_for, stub_log, temp_dir};

    const MP3: &[u8] = b"\xff\xfb\x90\x00audio";

    #[test]
    fn listings_fill_the_index_of_their_own_server() {
        let dir = temp_dir("music-index");
        let (url, log) = stub_log(vec![
            (
                200,
                json!({"items": [{"rom_file_id": 5, "stream_url": "/s/5"}]}),
            ),
            (404, json!({"detail": "gone"})),
        ]);
        let core = core_for(&dir, &url);
        let page =
            music_track_page_from(&core, "tracks", &json!({"limit": "5", "junk": "x"})).unwrap();
        assert_eq!(page["items"][0]["stream"], "/api/music/stream/5");
        assert!(log.lock().unwrap()[0].starts_with("GET /api/music/tracks?limit=5 "));
        let server = active_server_id(core.status.config());
        assert_eq!(core.music.source(&server, 5).unwrap().stream, "/s/5");
        assert!(core.music.source("another", 5).is_none());
        let missing = music_track_page_from(&core, "playlists/9/tracks", &json!({})).unwrap_err();
        assert_eq!(missing.status, 404);
    }

    #[test]
    fn an_upload_is_tagged_renamed_scanned_and_listed() {
        let dir = temp_dir("soundtrack-upload");
        let (url, log) = stub_log(vec![
            (200, json!({})),
            (403, json!({})),
            (
                200,
                json!([{"file_id": 8, "file_name": "03 - New.mp3", "file_size_bytes": 4}]),
            ),
        ]);
        let core = core_for(&dir, &url);
        let body = json!({"file_name": "raw.mp3", "content": "//uQAGF1ZGlv",
                          "tags": {"title": "New", "track": "3", "junk": "x"}});
        let out = upload_rom_soundtrack_from(&core, 2, &body).unwrap();
        assert_eq!(out["scanned"], false);
        assert_eq!(out["can_write"], true);
        assert_eq!(out["bytes"], 4);
        let log = log.lock().unwrap();
        assert!(
            log[0].starts_with("POST /api/roms/2/soundtracks "),
            "{}",
            log[0]
        );
        assert!(log[0].contains("filename=\"03 - New.mp3\""), "{}", log[0]);
        assert!(log[0].contains("TIT2"));
        assert!(log[1].starts_with("POST /api/tasks/scan "));
    }

    #[test]
    fn a_refused_write_is_remembered_with_its_reason() {
        let dir = temp_dir("soundtrack-refused");
        let (url, _) = stub_log(vec![(403, json!({})), (200, json!([]))]);
        let core = core_for(&dir, &url);
        let refused = delete_rom_soundtrack_from(&core, 2, 8).unwrap_err();
        assert_eq!(refused.status, 400);
        let listing = rom_soundtracks_from(&core, 2).unwrap();
        assert_eq!(listing["can_write"], false);
        assert!(listing["reason"].as_str().unwrap().contains("roms.write"));
    }

    #[test]
    fn a_retag_reports_the_files_it_could_not_rewrite() {
        let dir = temp_dir("soundtrack-retag");
        let files = json!([
            {"file_id": 1, "file_name": "01 - Go.vgm"},
            {"file_id": 2, "file_name": "02 - Stop.mp3"},
        ]);
        // The stub answers JSON only, so the mp3's bytes are not an mp3.
        let (url, log) = stub_log(vec![
            (200, files.clone()),
            (200, json!("not audio")),
            (200, files),
        ]);
        let core = core_for(&dir, &url);
        let out = retag_rom_soundtracks_from(&core, 2, &json!({"album": "OST"})).unwrap();
        assert_eq!(out["retagged"], json!([]));
        assert_eq!(out["failed"].as_array().unwrap().len(), 2);
        let log = log.lock().unwrap();
        assert!(log[1].starts_with("GET /api/roms/2/files/content/02%20-%20Stop.mp3 "));
        assert_eq!(log.len(), 3, "nothing was uploaded or scanned: {log:?}");
    }

    #[test]
    fn a_retag_numbers_each_disc_and_replaces_a_renamed_file() {
        use std::io::Write;
        use std::net::TcpListener;
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("http://{}", listener.local_addr().unwrap());
        let seen = Arc::new(Mutex::new(Vec::<(String, Vec<u8>)>::new()));
        let log = seen.clone();
        std::thread::spawn(move || {
            for mut stream in listener.incoming().flatten() {
                let mut reader = std::io::BufReader::new(stream.try_clone().unwrap());
                let Some((head, body)) = crate::front::tests::read_whole(&mut reader) else {
                    continue;
                };
                let answer: Vec<u8> = if head.contains("/soundtracks/metadata") {
                    json!([
                        {"file_id": 1, "file_name": "Intro.mp3", "track_meta": {"disc": 1}},
                        {"file_id": 2, "file_name": "Finale.mp3", "track_meta": {"disc": 2}},
                    ])
                    .to_string()
                    .into_bytes()
                } else if head.contains("/files/content/") {
                    MP3.to_vec()
                } else {
                    b"{}".to_vec()
                };
                log.lock().unwrap().push((head, body));
                let head = format!(
                    "HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                    answer.len()
                );
                let _ = stream.write_all(&[head.as_bytes(), &answer].concat());
            }
        });
        let dir = temp_dir("soundtrack-retag-discs");
        let core = core_for(&dir, &url);
        let body = json!({"album": "OST", "rename": true, "file_ids": [1, 2]});
        let out = retag_rom_soundtracks_from(&core, 9, &body).unwrap();
        assert_eq!(out["failed"], json!([]));
        assert_eq!(out["retagged"][1]["tags"]["disc"], "2");
        assert_eq!(out["retagged"][1]["tags"]["track"], "1");
        let seen = seen.lock().unwrap();
        let uploads: Vec<String> = seen
            .iter()
            .filter(|(head, _)| head.starts_with("POST /api/roms/9/soundtracks"))
            .map(|(_, body)| String::from_utf8_lossy(body).into_owned())
            .collect();
        assert!(uploads[0].contains("filename=\"1-01 - Intro.mp3\""));
        assert!(uploads[1].contains("filename=\"2-01 - Finale.mp3\""));
        assert!(uploads[1].contains("audio"));
        let deletes = seen
            .iter()
            .filter(|(head, _)| head.starts_with("DELETE /api/roms/9/soundtracks/"));
        assert_eq!(deletes.count(), 2);
    }
}
