//! The game shelf: the cached library, its rows and the lists built from them
//! (`library_roms`, `enrich_rom`, `roms`, `genre_shelves` and the collection
//! grids in `rommarcade/server.py`).

use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::PathBuf;
use std::sync::{Arc, Mutex, MutexGuard, PoisonError};
use std::time::{Duration, Instant};

use serde_json::{json, Value};

use super::core::{
    active_client, active_server_id, collections_from, favorites_from, int_of, or_empty,
    play_next_from, virtual_collections_from, visibility_sets, CommandError, CoreState,
    VIRTUAL_KINDS,
};
use super::emulation::away;
use super::platforms::platforms;
use crate::domain::config::truthy;
use crate::domain::library::{
    self, page_library, positive_float, release_timestamp_ms, rom_genres, shelf_roms, sort_roms,
    PageOptions,
};
use crate::domain::naming::{install_path, rom_file};
use crate::domain::romm::RomsQuery;

const LIBRARY_TTL: Duration = Duration::from_secs(600);
/// How often RomM is asked whether its game count still matches.
const PROBE_INTERVAL: Duration = Duration::from_secs(30);

/// Query parameters as the page sent them: keys repeat.
pub type Query = Vec<(String, String)>;

pub(super) fn first<'a>(query: &'a Query, key: &str) -> &'a str {
    query
        .iter()
        .find(|(name, _)| name == key)
        .map_or("", |(_, value)| value.trim())
}

/// Every value of a repeated key; one value may also hold several by comma.
pub(super) fn all(query: &Query, key: &str) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    for (_, value) in query.iter().filter(|(name, _)| name == key) {
        for part in value.split(',').map(str::trim) {
            if !part.is_empty() && !out.iter().any(|seen| seen == part) {
                out.push(part.to_string());
            }
        }
    }
    out
}

/// The platform keys a request narrows to; none means every platform.
pub(super) fn platform_keys(query: &Query) -> Vec<String> {
    let mut keys = all(query, "platform");
    if keys.is_empty() {
        keys = all(query, "platform_id");
    }
    if keys.iter().any(|key| matches!(key.as_str(), "all" | "*")) {
        keys.clear();
    }
    keys
}

pub(super) fn number(query: &Query, key: &str, default: i64, low: i64, high: i64) -> usize {
    let value = first(query, key).parse::<i64>().unwrap_or(default);
    value.clamp(low, high) as usize
}

pub(super) fn flag(query: &Query, key: &str) -> bool {
    matches!(
        first(query, key).to_lowercase().as_str(),
        "1" | "true" | "yes"
    )
}

fn sort_of(query: &Query) -> &str {
    Some(first(query, "sort"))
        .filter(|sort| !sort.is_empty())
        .unwrap_or("name")
}

// -- the cached library -----------------------------------------------------

#[derive(Clone)]
struct Copy {
    server: String,
    at: Instant,
    probed: Option<Instant>,
    /// RomM's list changed: only good for when a rebuild fails.
    moved: bool,
    /// RomM's own count, which says whether its list moved.
    total: usize,
    items: Arc<Vec<Value>>,
}

#[derive(Default)]
pub struct ShelfState {
    copy: Mutex<Option<Copy>>,
    /// One build at a time; the next reader finds its result.
    building: Mutex<()>,
    /// Servers whose saved snapshot was already read in this run.
    restored: Mutex<HashSet<String>>,
    /// The entries read so far and RomM's total, while a build runs.
    reading: Mutex<Option<(usize, usize)>>,
}

pub struct Library {
    pub items: Arc<Vec<Value>>,
    /// The last copy, served because RomM did not answer.
    pub stale: bool,
}

fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

impl ShelfState {
    fn copy_of(&self, server: &str) -> Option<Copy> {
        lock(&self.copy)
            .clone()
            .filter(|copy| copy.server == server)
    }

    /// Games per platform folder, once the library was read in this run.
    pub fn counts(&self, server: &str) -> Option<HashMap<String, i64>> {
        let copy = self.copy_of(server)?;
        let mut out = HashMap::new();
        for rom in copy
            .items
            .iter()
            .filter(|rom| !truthy(&rom["hidden_sibling"]))
        {
            let slug = or_empty(rom.get("platform_fs_slug"));
            let slug = if slug.is_empty() {
                or_empty(rom.get("platform_slug"))
            } else {
                slug
            };
            *out.entry(slug).or_default() += 1;
        }
        Some(out)
    }

    /// The next reader builds the library again.
    pub fn forget(&self) {
        *lock(&self.copy) = None;
    }

    #[cfg(test)]
    pub fn put(&self, server: &str, items: Vec<Value>) {
        *lock(&self.copy) = Some(Copy {
            server: server.to_string(),
            at: Instant::now(),
            probed: Some(Instant::now()),
            moved: false,
            total: items.len(),
            items: Arc::new(items),
        });
    }

    #[cfg(test)]
    pub fn is_empty(&self) -> bool {
        lock(&self.copy).is_none()
    }
}

/// `<cache>/libraries/<server>.json`, kept between runs.
fn snapshot_path(core: &CoreState, server: &str) -> Option<PathBuf> {
    let safe: String = server
        .chars()
        .filter(|ch| ch.is_alphanumeric() || matches!(ch, '-' | '_'))
        .take(64)
        .collect();
    (!safe.is_empty()).then(|| {
        core.cache_dir
            .join("libraries")
            .join(format!("{safe}.json"))
    })
}

/// The library of an earlier run, so the first page does not wait for RomM.
fn restore(core: &CoreState, server: &str) -> Option<Copy> {
    if !lock(&core.shelf.restored).insert(server.to_string()) {
        return None;
    }
    let text = fs::read_to_string(snapshot_path(core, server)?).ok()?;
    let mut saved: Value = serde_json::from_str(&text).ok()?;
    if int_of(saved.get("schema")) != 1 {
        return None;
    }
    let total = saved.get("total")?.as_u64()? as usize;
    let Value::Array(items) = saved["items"].take() else {
        return None;
    };
    Some(Copy {
        server: server.to_string(),
        at: Instant::now(),
        probed: None,
        moved: false,
        total,
        items: Arc::new(items),
    })
}

/// Drop the library of an earlier run: the profile now points elsewhere.
pub fn discard_saved(core: &CoreState, server: &str) {
    if let Some(path) = snapshot_path(core, server) {
        let _ = fs::remove_file(path);
    }
}

fn save(core: &CoreState, copy: &Copy) {
    let Some(path) = snapshot_path(core, &copy.server) else {
        return;
    };
    let body = json!({
        "schema": 1,
        "saved_at": unix_now(),
        "total": copy.total,
        "items": &*copy.items,
    });
    let temp = path.with_extension(format!("json.{}.rust.tmp", std::process::id()));
    let written = fs::create_dir_all(core.cache_dir.join("libraries"))
        .and_then(|()| fs::write(&temp, body.to_string()))
        .and_then(|()| fs::rename(&temp, &path));
    if let Err(error) = written {
        println!("rommarcade: library snapshot could not be saved: {error}");
    }
}

fn unix_now() -> f64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_or(0.0, |since| since.as_secs_f64())
}

/// Whether RomM still has the number of entries this copy was built from.  A
/// scan another client started never tells this app, so it asks now and then.
fn current(core: &CoreState, copy: &Copy) -> bool {
    if copy.at.elapsed() >= LIBRARY_TTL {
        return false;
    }
    {
        let mut held = lock(&core.shelf.copy);
        let Some(held) = held.as_mut().filter(|held| held.server == copy.server) else {
            return false;
        };
        if held.moved {
            return false;
        }
        if held
            .probed
            .is_some_and(|probed| probed.elapsed() < PROBE_INTERVAL)
        {
            return true;
        }
        held.probed = Some(Instant::now());
    }
    let query = RomsQuery {
        limit: 1,
        ..RomsQuery::new()
    };
    let answer = active_client(core.status.config())
        .ok()
        .and_then(|client| client.roms(&query).ok());
    // No answer is no news.
    let same = answer.is_none_or(|answer| int_of(answer.get("total")) == copy.total as i64);
    if !same {
        let mut held = lock(&core.shelf.copy);
        if let Some(held) = held.as_mut().filter(|held| held.server == copy.server) {
            held.moved = true;
        }
    }
    same
}

/// Every game on the active server, from memory while it is current.
pub fn library(core: &CoreState) -> Result<Library, CommandError> {
    let server = active_server_id(core.status.config());
    let cached = || {
        core.shelf
            .copy_of(&server)
            .filter(|copy| current(core, copy))
            .map(|copy| Library {
                items: copy.items,
                stale: false,
            })
    };
    if let Some(library) = cached() {
        return Ok(library);
    }
    let _building = lock(&core.shelf.building);
    if core.shelf.copy_of(&server).is_none() {
        if let Some(copy) = restore(core, &server) {
            *lock(&core.shelf.copy) = Some(copy);
        }
    }
    if let Some(library) = cached() {
        return Ok(library);
    }
    let client = active_client(core.status.config())?;
    *lock(&core.shelf.reading) = Some((0, 0));
    let progress = |read, total| *lock(&core.shelf.reading) = Some((read, total));
    let fetched = library::fetch_library(&client, library::MAX_LIBRARY, &progress, None);
    *lock(&core.shelf.reading) = None;
    match fetched {
        Ok(report) => {
            let copy = Copy {
                server,
                at: Instant::now(),
                probed: Some(Instant::now()),
                moved: false,
                total: report.server_total,
                items: Arc::new(report.items),
            };
            save(core, &copy);
            let items = copy.items.clone();
            *lock(&core.shelf.copy) = Some(copy);
            Ok(Library {
                items,
                stale: false,
            })
        }
        // "RomM would not answer" must not read as "the library is empty".
        Err(error) => match core.shelf.copy_of(&server) {
            Some(copy) => Ok(Library {
                items: copy.items,
                stale: true,
            }),
            None => Err(CommandError::new(
                if error.auth_failed() { 401 } else { 502 },
                error.message,
            )),
        },
    }
}

/// A row of the shelf already in memory; never asks RomM.
pub(crate) fn cached_rom(core: &CoreState, rom_id: i64) -> Option<Value> {
    let copy = core
        .shelf
        .copy_of(&active_server_id(core.status.config()))?;
    if copy.at.elapsed() >= LIBRARY_TTL {
        return None;
    }
    copy.items
        .iter()
        .find(|rom| int_of(rom.get("id")) == rom_id)
        .cloned()
}

/// Read the library again.
fn reload(core: &CoreState) -> Result<Library, CommandError> {
    core.shelf.forget();
    core.search.forget();
    library(core)
}

/// `POST /api/library/refresh`.
pub fn refresh_from(core: &CoreState) -> Result<Value, CommandError> {
    Ok(json!({"ok": true, "games": reload(core)?.items.len()}))
}

/// `GET /api/library/read`: read the library from RomM for the setup, and say
/// what is in it.  A saved copy is no answer here: the question is whether this
/// address and sign-in can read it now.
pub fn read_from(core: &CoreState) -> Result<Value, CommandError> {
    let server = active_server_id(core.status.config());
    let had = !lock(&core.shelf.restored).insert(server.clone());
    let library = reload(core).inspect_err(|_| {
        if !had {
            lock(&core.shelf.restored).remove(&server);
        }
    })?;
    let platforms: HashSet<String> = library
        .items
        .iter()
        .map(|rom| or_empty(rom.get("platform_fs_slug")))
        .collect();
    Ok(json!({"games": library.items.len(), "platforms": platforms.len()}))
}

/// `GET /api/library/progress`: how far that read is; `total` is 0 until RomM
/// said how much there is.
pub fn progress_from(core: &CoreState) -> Value {
    let reading = *lock(&core.shelf.reading);
    let (read, total) = reading.unwrap_or_default();
    json!({"reading": reading.is_some(), "read": read, "total": total})
}

// -- rows -------------------------------------------------------------------

/// What a shelf row says beside RomM's own fields.
struct Shelf {
    platforms: Vec<Value>,
    by_key: HashMap<String, usize>,
    favorites: HashSet<i64>,
    play_next: HashSet<i64>,
}

fn id_set(answer: Result<Value, CommandError>) -> HashSet<i64> {
    // A shelf still paints when collections cannot be read; the stars wait.
    let answer = answer.unwrap_or(Value::Null);
    let ids = answer["ids"].as_array().into_iter().flatten();
    ids.map(|id| int_of(Some(id))).collect()
}

impl Shelf {
    fn open(core: &CoreState) -> Result<Self, CommandError> {
        let platforms = platforms(core)?;
        let mut by_key = HashMap::new();
        for (index, platform) in platforms.iter().enumerate() {
            for key in ["id", "slug", "fs_slug"] {
                let key = or_empty(platform.get(key)).to_lowercase();
                if !key.is_empty() {
                    by_key.insert(key, index);
                }
            }
        }
        Ok(Shelf {
            platforms,
            by_key,
            favorites: id_set(favorites_from(core, false)),
            play_next: id_set(play_next_from(core, false)),
        })
    }

    fn platform(&self, key: &str) -> Option<&Value> {
        self.by_key
            .get(&key.to_lowercase())
            .map(|index| &self.platforms[*index])
    }

    fn rows(&self, core: &CoreState, roms: &[&Value]) -> Vec<Value> {
        let ids: Vec<i64> = roms.iter().map(|rom| int_of(rom.get("id"))).collect();
        let own = core.status.config().game_emulators();
        roms.iter()
            .zip(core.state.marks(&ids))
            .map(|(rom, (installed, played))| {
                let emulator = own.get(&int_of(rom.get("id"))).map_or("", String::as_str);
                self.row(core, rom, installed, played, emulator)
            })
            .collect()
    }

    /// `enrich_rom` without its detail half.
    fn row(
        &self,
        core: &CoreState,
        rom: &Value,
        installed: Option<Value>,
        played: bool,
        emulator: &str,
    ) -> Value {
        let slug = or_empty(rom.get("platform_fs_slug"));
        let slug = if slug.is_empty() {
            or_empty(rom.get("platform_slug"))
        } else {
            slug
        };
        let platform = if slug.is_empty() {
            self.platform(&or_empty(rom.get("platform_id")))
        } else {
            self.platform(&slug)
        };
        let platform = platform.unwrap_or(&Value::Null);
        let mut own = Value::Null;
        if !emulator.is_empty() {
            own = platform["local"].clone();
            super::emulation::apply_game_emulator(core, emulator, &slug, &mut own);
        }
        let mapping = if own.is_null() {
            &platform["local"]
        } else {
            &own
        };
        let file = rom_file(rom).unwrap_or(Value::Null);
        let id = int_of(rom.get("id"));
        let either = |left: String, right: String| if left.is_empty() { right } else { left };
        let fs_name = or_empty(rom.get("fs_name"));
        let steam = int_of(rom.get("steam_id"));
        json!({
            "id": rom["id"],
            "name": either(or_empty(rom.get("name")), fs_name.clone()),
            "platform_id": rom["platform_id"],
            "platform_slug": rom["platform_slug"],
            "platform_fs_slug": slug,
            "platform_name": or_empty(rom.get("platform_display_name")),
            "platform_company": either(
                or_empty(platform.get("family_name")),
                or_empty(platform.get("manufacturer")),
            ),
            "size": int_of(rom.get("fs_size_bytes")),
            "has_multiple_files": truthy(&rom["has_multiple_files"]),
            "cover": either(or_empty(rom.get("path_cover_large")), or_empty(rom.get("url_cover"))),
            "cover_small": or_empty(rom.get("path_cover_small")),
            "file_name": either(or_empty(file.get("file_name")), fs_name.clone()),
            "fs_name": fs_name,
            "created_at": or_empty(rom.get("created_at")),
            "first_release_date": release_timestamp_ms(rom.pointer("/metadatum/first_release_date")),
            "average_rating": positive_float(rom.pointer("/metadatum/average_rating")),
            "hltb_main_story": positive_float(rom.pointer("/hltb_metadata/main_story"))
                .map(|seconds| seconds as i64),
            "languages": text_list(&rom["languages"]),
            "regions": text_list(&rom["regions"]),
            "target": install_path(rom, mapping).unwrap_or_default(),
            "installed": installed,
            "has_playtime": played,
            "release_type": or_empty(file.get("category")),
            "version": or_empty(rom.get("version")),
            "steam_id": (steam != 0).then_some(steam),
            "mapping": public_mapping(mapping),
            "version_count": int_of(rom.get("version_count")).max(1),
            "versions": rom.get("versions").filter(|rows| truthy(rows)).cloned().unwrap_or(json!([])),
            "favorite": self.favorites.contains(&id),
            "play_next": self.play_next.contains(&id),
            "genres": rom_genres(rom),
        })
    }
}

/// Shelf rows for games from any source.
pub(crate) fn rows_for(core: &CoreState, roms: &[&Value]) -> Result<Vec<Value>, CommandError> {
    Ok(Shelf::open(core)?.rows(core, roms))
}

/// `_public_mapping`: what the page may rely on, whatever the platform row has.
fn public_mapping(mapping: &Value) -> Value {
    let mut out = json!({});
    for key in [
        "platform",
        "dir",
        "path",
        "launcher",
        "launcher_name",
        "launcher_path",
        "launcher_url",
        "bios_folder",
        "storage_folder",
        "core",
        "emulator_choice",
        "game_emulator",
        "states_root",
        "source",
    ] {
        out[key] = json!(or_empty(mapping.get(key)));
    }
    for (key, default) in [
        ("enabled", true),
        ("exists", false),
        ("launcher_ready", false),
        ("core_ready", true),
        ("core_required", false),
        ("other_build", false),
        ("ready", false),
    ] {
        out[key] = json!(mapping.get(key).map_or(default, truthy));
    }
    for key in [
        "bios_required",
        "bios_missing",
        "bios_status",
        "storage_status",
        "storage_missing",
        "core_missing",
        "setup",
        "emulators",
    ] {
        let rows = mapping.get(key).filter(|rows| rows.is_array());
        out[key] = rows.cloned().unwrap_or(json!([]));
    }
    out
}

/// `_text_list`: labels from whichever shape RomM sent, once each.
fn text_list(value: &Value) -> Vec<String> {
    let entries = match value {
        Value::String(_) => std::slice::from_ref(value),
        Value::Array(entries) => entries,
        _ => &[],
    };
    let mut out: Vec<String> = Vec::new();
    for entry in entries {
        let name = || Some(or_empty(entry.get("name"))).filter(|name| !name.is_empty());
        let text = match entry {
            Value::Object(_) => name().unwrap_or_else(|| or_empty(entry.get("value"))),
            entry => or_empty(Some(entry)),
        };
        let text = text.trim();
        if !text.is_empty() && !out.iter().any(|seen| seen == text) {
            out.push(text.to_string());
        }
    }
    out
}

/// Whether a game sits on this platform, by id or by either slug.
fn on_platform(rom: &Value, platform: &Value) -> bool {
    let slugs = ["slug", "fs_slug"].map(|key| or_empty(platform.get(key)).to_lowercase());
    int_of(rom.get("platform_id")) == int_of(platform.get("id"))
        || ["platform_slug", "platform_fs_slug"]
            .iter()
            .any(|key| slugs.contains(&or_empty(rom.get(*key)).to_lowercase()))
}

/// Keeps the games on any of the platforms `keys` name; no keys keep them all.
pub(super) fn keep_platforms(
    items: &mut Vec<Value>,
    platforms: &[Value],
    keys: &[String],
) -> Result<(), CommandError> {
    if keys.is_empty() {
        return Ok(());
    }
    let mut wanted = Vec::new();
    for key in keys {
        let key = key.to_lowercase();
        let named = |platform: &&Value| {
            ["id", "slug", "fs_slug"]
                .iter()
                .any(|field| or_empty(platform.get(*field)).to_lowercase() == key)
        };
        let found = platforms.iter().find(named);
        wanted.push(
            found
                .ok_or_else(|| CommandError::new(404, "No such platform in this RomM library."))?,
        );
    }
    items.retain(|rom| wanted.iter().any(|platform| on_platform(rom, platform)));
    Ok(())
}

// -- lists ------------------------------------------------------------------

pub(super) fn visible(core: &CoreState, library: &Library) -> Vec<Value> {
    let (hidden, allow) = visibility_sets(core.status.config());
    shelf_roms(&library.items, &hidden, &allow)
}

/// `GET /api/roms`.
pub fn roms_from(core: &CoreState, query: &Query) -> Result<Value, CommandError> {
    let either = |left, right| match first(query, left) {
        "" => first(query, right),
        value => value,
    };
    let library = if flag(query, "fresh") {
        reload(core)?
    } else {
        library(core)?
    };
    let shelf = Shelf::open(core)?;
    let mut items = visible(core, &library);
    keep_platforms(&mut items, &shelf.platforms, &platform_keys(query))?;
    let mut page = page_library(
        &items,
        &PageOptions {
            search: either("search", "search_term").to_string(),
            limit: number(query, "limit", 60, 1, 500),
            offset: number(query, "offset", 0, 0, 10_000_000),
            sort: sort_of(query).to_string(),
            genres: all(query, "genre"),
            stale: library.stale,
        },
    );
    let found: Vec<&Value> = page["items"].as_array().into_iter().flatten().collect();
    let rows = shelf.rows(core, &found);
    page["items"] = json!(rows);
    Ok(page)
}

fn genre_keys(rom: &Value) -> HashSet<String> {
    rom_genres(rom)
        .iter()
        .map(|genre| genre.to_lowercase())
        .collect()
}

/// `GET /api/genre-shelves`: home rows of one genre each.  Genres this machine
/// plays lead, then the library's largest.
pub fn genre_shelves_from(core: &CoreState, query: &Query) -> Result<Value, CommandError> {
    let limit = number(query, "limit", 6, 1, 12);
    let per = number(query, "per", 18, 1, 50);
    let library = library(core)?;
    let shelf = Shelf::open(core)?;
    let items = visible(core, &library);
    let by_id: HashMap<i64, &Value> = items
        .iter()
        .map(|rom| (int_of(rom.get("id")), rom))
        .collect();
    let mut spellings: HashMap<String, String> = HashMap::new();
    // Plays of a genre, and how recent its latest one is.
    let mut plays: HashMap<String, (usize, usize)> = HashMap::new();
    let mut played = 0;
    for (rank, entry) in core.state.history(300).iter().enumerate() {
        let Some(rom) = by_id.get(&int_of(entry.get("rom_id"))) else {
            continue;
        };
        played += 1;
        for genre in rom_genres(rom) {
            let key = genre.to_lowercase();
            plays.entry(key.clone()).or_insert((0, rank)).0 += 1;
            spellings.entry(key).or_insert(genre);
        }
    }
    let mut by_genre: HashMap<String, Vec<&Value>> = HashMap::new();
    for rom in &items {
        for genre in rom_genres(rom) {
            spellings.entry(genre.to_lowercase()).or_insert(genre);
        }
        for key in genre_keys(rom) {
            by_genre.entry(key).or_default().push(rom);
        }
    }
    let mut ordered: Vec<(&String, &Vec<&Value>)> = by_genre.iter().collect();
    ordered.sort_by_key(|(key, games)| {
        let (count, rank) = plays.get(*key).copied().unwrap_or((0, 0));
        // Only an unplayed genre is placed by its size.
        let size = if count == 0 { games.len() } else { 0 };
        (
            std::cmp::Reverse(count),
            rank,
            std::cmp::Reverse(size),
            (*key).clone(),
        )
    });
    let added = |rom: &Value| match or_empty(rom.get("created_at")) {
        created if created.is_empty() => or_empty(rom.get("updated_at")),
        created => created,
    };
    let mut rows: Vec<Value> = Vec::new();
    // A row of one or two cards reads as a bug, unless that is all there is.
    for minimum in [3, 1] {
        for (key, games) in ordered
            .iter()
            .filter(|(_, games)| games.len() >= minimum)
            .take(limit)
        {
            let mut games = (*games).clone();
            games.sort_by_key(|rom| std::cmp::Reverse(added(rom)));
            let genre = &spellings[*key];
            let total = games.len();
            games.truncate(per);
            rows.push(json!({
                "genre": genre,
                "title": format!("{genre} games"),
                "plays": plays.get(*key).map_or(0, |(count, _)| *count),
                "total": total,
                "items": shelf.rows(core, &games),
            }));
        }
        if !rows.is_empty() {
            break;
        }
    }
    Ok(json!({
        "rows": rows,
        "basis": if plays.is_empty() { "library" } else { "plays" },
        "played": played,
    }))
}

/// One collection's games, taken from the library so the cards carry the same
/// state as everywhere else.
fn collection_grid(
    core: &CoreState,
    collection: &Value,
    query: &Query,
) -> Result<Value, CommandError> {
    let order: HashMap<i64, usize> = collection["rom_ids"]
        .as_array()
        .into_iter()
        .flatten()
        .enumerate()
        .map(|(index, id)| (int_of(Some(id)), index))
        .collect();
    let library = library(core)?;
    let shelf = Shelf::open(core)?;
    let place = |rom: &Value| order.get(&int_of(rom.get("id"))).copied();
    let mut items = visible(core, &library);
    items.retain(|rom| place(rom).is_some());
    let wanted: HashSet<String> = all(query, "genre")
        .iter()
        .map(|genre| genre.to_lowercase())
        .collect();
    if !wanted.is_empty() {
        items.retain(|rom| !wanted.is_disjoint(&genre_keys(rom)));
    }
    match sort_of(query) {
        // The order the collection was built in, which is what a queue means.
        "added" => items.sort_by_key(place),
        sort => sort_roms(&mut items, sort),
    }
    let found: Vec<&Value> = items.iter().collect();
    Ok(json!({
        "items": shelf.rows(core, &found),
        "total": found.len(),
        "name": collection["name"],
        "collection": collection,
    }))
}

/// `GET /api/collections/{id}/roms`.
pub fn collection_roms_from(
    core: &CoreState,
    id: i64,
    query: &Query,
) -> Result<Value, CommandError> {
    let smart = flag(query, "smart");
    let snapshot = collections_from(core, false)?;
    let wanted = snapshot["collections"]
        .as_array()
        .into_iter()
        .flatten()
        .find(|row| int_of(row.get("id")) == id && truthy(&row["is_smart"]) == smart)
        .ok_or_else(no_collection)?;
    collection_grid(core, wanted, query)
}

fn no_collection() -> CommandError {
    CommandError::new(404, "No such collection.")
}

/// `GET /api/collections/virtual/roms`.
pub fn virtual_collection_roms_from(
    core: &CoreState,
    query: &Query,
) -> Result<Value, CommandError> {
    let id = first(query, "id");
    let kind = match first(query, "type") {
        "" => VIRTUAL_KINDS[0],
        kind => kind,
    };
    let mut kinds: Vec<&str> = VIRTUAL_KINDS
        .into_iter()
        .filter(|known| *known == kind)
        .collect();
    if kind != "all" {
        kinds.push("all");
    }
    for kind in kinds {
        let snapshot = virtual_collections_from(core, kind)?;
        let mut rows = snapshot["collections"].as_array().into_iter().flatten();
        if let Some(wanted) = rows.find(|row| or_empty(row.get("id")) == id) {
            return collection_grid(core, wanted, query);
        }
    }
    Err(no_collection())
}

#[tauri::command]
pub fn core_roms(
    core: tauri::State<'_, Arc<CoreState>>,
    query: Query,
) -> Result<Value, CommandError> {
    roms_from(&core, &query)
}

#[tauri::command]
pub fn core_genre_shelves(
    core: tauri::State<'_, Arc<CoreState>>,
    query: Query,
) -> Result<Value, CommandError> {
    genre_shelves_from(&core, &query)
}

#[tauri::command]
pub fn core_collection_roms(
    core: tauri::State<'_, Arc<CoreState>>,
    id: i64,
    query: Query,
) -> Result<Value, CommandError> {
    collection_roms_from(&core, id, &query)
}

#[tauri::command]
pub fn core_virtual_collection_roms(
    core: tauri::State<'_, Arc<CoreState>>,
    query: Query,
) -> Result<Value, CommandError> {
    virtual_collection_roms_from(&core, &query)
}

#[tauri::command]
pub fn core_library_refresh(core: tauri::State<'_, Arc<CoreState>>) -> Result<Value, CommandError> {
    refresh_from(&core)
}

#[tauri::command]
pub async fn core_library_read(
    core: tauri::State<'_, Arc<CoreState>>,
) -> Result<Value, CommandError> {
    away(core, |core| read_from(core)).await
}

#[tauri::command]
pub fn core_library_progress(core: tauri::State<'_, Arc<CoreState>>) -> Value {
    progress_from(&core)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::commands::core::tests::{core_for, stub_log};
    use crate::commands::platforms::copy_key;

    fn game(id: i64, name: &str, genres: &[&str]) -> Value {
        json!({
            "id": id, "name": name, "platform_id": 1, "platform_slug": "nes",
            "platform_fs_slug": "nes", "created_at": format!("2026-01-{id:02}"),
            "files": [{"file_name": format!("{name}.nes"), "is_top_level": true, "category": "game"}],
            "metadatum": {"genres": genres},
        })
    }

    fn page(games: &[Value]) -> (u16, Value) {
        (200, json!({"items": games, "total": games.len()}))
    }

    fn temp(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("rma-shelf-{name}-{}", uuid::Uuid::new_v4()));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn the_setup_reads_from_romm_and_not_from_an_earlier_run() {
        let games = [game(1, "A", &[]), game(2, "B", &[])];
        let (core, _) = core("setup-read", vec![page(&games), (401, json!({}))]);
        assert_eq!(progress_from(&core)["reading"], json!(false));
        assert_eq!(
            read_from(&core).unwrap(),
            json!({"games": 2, "platforms": 1})
        );
        assert_eq!(progress_from(&core)["reading"], json!(false));
        // The copy that read saved is on disk, and does not hide a refusal.
        core.shelf.forget();
        lock(&core.shelf.restored).clear();
        assert_eq!(read_from(&core).unwrap_err().status, 401);
        assert_eq!(progress_from(&core)["reading"], json!(false));
        // The library still opens with it.
        assert_eq!(library(&core).unwrap().items.len(), 2);
    }

    /// A core that knows one platform, and whose RomM answers
    /// `answers` in turn.
    fn core(name: &str, answers: Vec<(u16, Value)>) -> (CoreState, Arc<Mutex<Vec<String>>>) {
        let (url, log) = stub_log(answers);
        let dir = temp(name);
        let mut core = core_for(&dir, &url);
        core.cache_dir = dir;
        core.platforms.put(
            copy_key(&core),
            vec![json!({
                "id": 1, "slug": "nes", "fs_slug": "nes", "family_name": "Nintendo",
                "local": {"platform": "nes", "path": "/games/nes", "launcher": "mesen"},
            })],
        );
        (core, log)
    }

    fn query(text: &str) -> Query {
        let url = reqwest::Url::parse(&format!("http://x/?{text}")).unwrap();
        url.query_pairs().into_owned().collect()
    }

    fn names(answer: &Value) -> Vec<&str> {
        let items = answer["items"].as_array().unwrap();
        items
            .iter()
            .map(|rom| rom["name"].as_str().unwrap())
            .collect()
    }

    fn unprobed(core: &CoreState) {
        lock(&core.shelf.copy).as_mut().unwrap().probed = None;
    }

    #[test]
    fn a_moved_library_is_read_again_and_a_failure_serves_the_last_copy() {
        let one = [game(1, "A", &[])];
        let two = [game(1, "A", &[]), game(2, "B", &[])];
        let (core, log) = core(
            "moved",
            vec![
                page(&one),
                page(&one),
                page(&two),
                page(&two),
                page(&[]),
                (500, json!({})),
            ],
        );
        assert_eq!(library(&core).unwrap().items.len(), 1);
        assert_eq!(library(&core).unwrap().items.len(), 1);
        assert_eq!(log.lock().unwrap().len(), 1, "a fresh copy asks nothing");
        unprobed(&core);
        assert_eq!(library(&core).unwrap().items.len(), 1, "same count");
        unprobed(&core);
        assert_eq!(library(&core).unwrap().items.len(), 2, "one more on RomM");
        unprobed(&core);
        let last = library(&core).unwrap();
        assert_eq!((last.items.len(), last.stale), (2, true));
    }

    #[test]
    fn a_new_run_starts_from_the_saved_copy_but_a_refresh_does_not() {
        let games = [game(1, "A", &[])];
        let (first, _) = core("saved", vec![page(&games)]);
        library(&first).unwrap();
        let (mut second, log) = core("saved-2", vec![page(&games), page(&games)]);
        second.cache_dir = first.cache_dir.clone();
        assert_eq!(library(&second).unwrap().items.len(), 1);
        assert!(log.lock().unwrap()[0].contains("limit=1&"), "{log:?}");
        assert_eq!(
            refresh_from(&second).unwrap(),
            json!({"ok": true, "games": 1})
        );
        assert_eq!(log.lock().unwrap().len(), 2);
    }

    #[test]
    fn another_server_never_shows_this_ones_games() {
        let (core, _) = core("servers", vec![page(&[game(2, "Theirs", &[])])]);
        core.shelf.put("other", vec![game(1, "Ours", &[])]);
        assert!(cached_rom(&core, 1).is_none());
        let items = library(&core).unwrap().items;
        assert_eq!(items[0]["name"], "Theirs");
    }

    #[test]
    fn a_page_of_rows_carries_the_platform_and_this_machines_state() {
        let (core, _) = core("rows", vec![]);
        let games = vec![game(1, "Beta", &["RPG"]), game(2, "alpha", &["Puzzle"])];
        core.shelf.put("srv1", games);
        let all = roms_from(&core, &query("")).unwrap();
        assert_eq!(names(&all), ["alpha", "Beta"]);
        let row = &all["items"][1];
        let target = std::path::Path::new("/games/nes").join("Beta.nes");
        assert_eq!(row["target"], *target.to_string_lossy());
        assert_eq!(row["platform_company"], "Nintendo");
        assert_eq!(row["mapping"]["launcher"], "mesen");
        assert_eq!(row["mapping"]["core_ready"], true);
        assert!(row["mapping"].get("installed_count").is_none());
        let some = roms_from(&core, &query("platform=NES&genre=rpg,Sport&limit=x")).unwrap();
        assert_eq!((names(&some), &some["limit"]), (vec!["Beta"], &json!(60)));
        let none = roms_from(&core, &query("platform=snes")).unwrap_err();
        assert_eq!(none.status, 404);
    }

    #[test]
    fn several_platforms_show_the_games_of_any_of_them() {
        let platforms = json!([
            {"id": 1, "slug": "nes", "fs_slug": "nes"},
            {"id": 2, "slug": "snes", "fs_slug": "sfc"},
            {"id": 3, "slug": "n64", "fs_slug": "n64"},
        ]);
        let (core, _) = core("platforms", vec![]);
        core.platforms
            .put(copy_key(&core), platforms.as_array().unwrap().clone());
        let on = |id: i64, name: &str, genre: &str, platform: i64, slug: &str| {
            let mut rom = game(id, name, &[genre]);
            rom["platform_id"] = json!(platform);
            rom["platform_slug"] = json!(slug);
            rom["platform_fs_slug"] = json!(slug);
            rom
        };
        core.shelf.put(
            "srv1",
            vec![
                on(1, "A", "RPG", 1, "nes"),
                on(2, "B", "Puzzle", 2, "sfc"),
                on(3, "C", "Sport", 3, "n64"),
            ],
        );
        let shown = |text: &str| {
            let answer = roms_from(&core, &query(text)).unwrap();
            names(&answer).join("")
        };
        assert_eq!(shown("platform=nes&platform=SNES"), "AB");
        assert_eq!(shown("platform=1&platform=n64&genre=Sport"), "C");
        assert_eq!(shown("platform=nes&platform=all"), "ABC");
        let gone = roms_from(&core, &query("platform=nes&platform=gone")).unwrap_err();
        assert_eq!(gone.status, 404);
        let genres =
            crate::commands::core::genres_from(&core, &query("platform=nes&platform=snes"))
                .unwrap();
        let labels: Vec<&str> = genres["genres"]
            .as_array()
            .unwrap()
            .iter()
            .map(|genre| genre["name"].as_str().unwrap())
            .collect();
        assert_eq!(labels.len(), 2, "{labels:?}");
        assert!(labels.contains(&"RPG") && labels.contains(&"Puzzle"));
    }

    #[test]
    fn genre_rows_lead_with_what_is_played_here() {
        let (core, _) = core("genres", vec![]);
        let mut games: Vec<Value> = (1..=4).map(|id| game(id, "P", &["Puzzle"])).collect();
        games.extend((5..=7).map(|id| game(id, "R", &["RPG"])));
        games.push(game(8, "S", &["Sport"]));
        core.shelf.put("srv1", games);
        let titles = |answer: &Value| -> Vec<String> {
            let rows = answer["rows"].as_array().unwrap();
            rows.iter()
                .map(|row| row["genre"].as_str().unwrap().to_string())
                .collect()
        };
        let answer = genre_shelves_from(&core, &query("per=2")).unwrap();
        assert_eq!(titles(&answer), ["Puzzle", "RPG"], "one game is no row");
        assert_eq!(answer["basis"], "library");
        assert_eq!(answer["rows"][0]["total"], 4);
        assert_eq!(answer["rows"][0]["items"][0]["id"], 4, "newest first");
        assert_eq!(answer["rows"][0]["items"].as_array().unwrap().len(), 2);
        fs::write(
            core.cache_dir.join("state.json"),
            json!({"history": [{"rom_id": 5}, {"rom_id": 99}]}).to_string(),
        )
        .unwrap();
        let answer = genre_shelves_from(&core, &query("")).unwrap();
        assert_eq!(titles(&answer), ["RPG", "Puzzle"]);
        assert_eq!(
            (&answer["basis"], &answer["played"]),
            (&json!("plays"), &json!(1))
        );
    }

    #[test]
    fn a_collection_keeps_its_own_order_when_asked() {
        let collections = json!([{"id": 4, "name": "Queue", "rom_ids": [3, 1, 9]}]);
        let (core, _) = core("collection", vec![(200, collections), (200, json!([]))]);
        let games = vec![game(1, "A", &[]), game(2, "B", &[]), game(3, "C", &[])];
        core.shelf.put("srv1", games);
        let mine = collection_roms_from(&core, 4, &query("sort=added")).unwrap();
        assert_eq!((names(&mine), &mine["total"]), (vec!["C", "A"], &json!(2)));
        let mine = collection_roms_from(&core, 4, &query("")).unwrap();
        assert_eq!(names(&mine), ["A", "C"]);
        let smart = collection_roms_from(&core, 4, &query("smart=1")).unwrap_err();
        assert_eq!(smart.status, 404);
    }
}
