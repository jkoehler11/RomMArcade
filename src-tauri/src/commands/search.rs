//! One ranked search over everything held here: games, soundtracks, saves,
//! save states, BIOS files and installed games.
//!
//! The pool is read once and kept for a few minutes; a search never waits for
//! RomM after that.  Each hit carries what its row and its detail pane need.

use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::path::Path;
use std::sync::{Arc, Mutex, MutexGuard, PoisonError};
use std::time::{Duration, Instant};

use serde_json::{json, Value};

use super::core::{
    active_client, active_server_id, emulation_bios_from, emulation_saves_from,
    emulation_status_from, favorites_from, int_of, or_empty, visibility_sets, CommandError,
    CoreState,
};
use super::emulation::away;
use super::facets::{platform_tag, tags_of, Filters, Tags};
use super::platforms::platforms;
use super::shelf::{all, first, flag, id_set, library, number, visible, Query};
use crate::domain::config::truthy;
use crate::domain::library::{platform_keys_visible, rom_platform_visible, splitext};
use crate::domain::{music, naming::rom_target_name};

/// In the order the groups are shown.
const TYPES: [&str; 6] = ["game", "soundtrack", "save", "state", "bios", "install"];
/// The types read from this computer, one platform at a time.
const LOCAL: [&str; 3] = ["bios", "save", "state"];
const TTL: Duration = Duration::from_secs(300);
const TRACK_LIMIT: i64 = 1000;
const TRACK_PAGES: i64 = 50;
/// How deep below an emulator's state folder its files are looked for.
const STATE_DEPTH: usize = 3;

/// Why a type could not be read, in the codes the page has sentences for.
type Cause = &'static str;
/// The causes that mean there is nothing to read, not that reading failed.
const NOTHING_HERE: [Cause; 3] = ["unavailable", "emulation_off", "emulation_not_configured"];

#[derive(Default)]
struct Pool {
    /// Each hit, with what it can be filtered by.
    rows: HashMap<&'static str, Vec<(Value, Tags)>>,
    /// Types with no row to stand behind.
    unavailable: BTreeMap<&'static str, Cause>,
    /// Types some platforms did not answer for: their count is a floor.
    partial: BTreeMap<&'static str, Cause>,
}

#[derive(Default)]
pub struct SearchState {
    /// What the pool was read from, and when.
    pool: Mutex<Option<(String, Instant, Arc<Pool>)>>,
    building: Mutex<()>,
}

fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

impl SearchState {
    pub fn forget(&self) {
        *lock(&self.pool) = None;
    }
}

// -- ranking --------------------------------------------------------------------

/// The only form ranking compares.
fn fold(text: &str) -> String {
    let text = text.split_whitespace().collect::<Vec<_>>().join(" ");
    text.to_lowercase().replace('ß', "ss")
}

fn starts_a_word(text: &str, term: &str) -> bool {
    text.match_indices(term).any(|(at, _)| {
        let before = text[..at].chars().next_back();
        !before.is_some_and(char::is_alphanumeric)
    })
}

/// How well a row answers a folded query, and by which field.
fn rank(term: &str, row: &Value) -> Option<(i64, &'static str)> {
    let text = |key: &str| fold(row[key].as_str().unwrap_or(""));
    let title = text("title");
    if title.starts_with(term) {
        Some((100, "title"))
    } else if starts_a_word(&title, term) {
        Some((80, "title"))
    } else if title.contains(term) {
        Some((60, "title"))
    } else if text("subtitle").contains(term) {
        Some((40, "subtitle"))
    } else if text("platform").contains(term) {
        Some((20, "platform"))
    } else {
        None
    }
}

// -- rows -----------------------------------------------------------------------

/// The first of some fields that says anything.
fn text(row: &Value, keys: &[&str]) -> String {
    keys.iter()
        .map(|key| or_empty(row.get(*key)))
        .find(|value| !value.is_empty())
        .unwrap_or_default()
}

fn field(label: &str, value: &str) -> Value {
    let value = value.trim();
    let state = if value.is_empty() { "none" } else { "value" };
    json!({"label": label, "value": value, "state": state})
}

fn human_size(size: i64) -> String {
    if size <= 0 {
        return String::new();
    }
    if size < 1024 {
        return format!("{size} B");
    }
    let mut size = size as f64 / 1024.0;
    for unit in ["KB", "MB", "GB"] {
        if size < 1024.0 {
            return format!("{size:.1} {unit}");
        }
        size /= 1024.0;
    }
    format!("{size:.1} TB")
}

/// The parts of a hit that are not its own fields.
struct Hit<'a> {
    kind: &'static str,
    id: Value,
    title: &'a str,
    subtitle: &'a str,
    platform: &'a str,
    slug: &'a str,
    thumb: Option<String>,
    route: String,
}

impl Hit<'_> {
    fn row(self, fields: Vec<Value>) -> Value {
        json!({
            "type": self.kind,
            "id": self.id,
            "title": self.title.trim(),
            "subtitle": self.subtitle.trim(),
            "platform": self.platform.trim(),
            "platform_slug": self.slug,
            "thumb": self.thumb,
            "route": self.route,
            "fields": fields,
        })
    }
}

const PLATFORM_NAME: [&str; 2] = ["platform_name", "platform_display_name"];
const PLATFORM_SLUG: [&str; 2] = ["platform_fs_slug", "platform_slug"];

fn cover(rom: &Value) -> Option<String> {
    (!rom["id"].is_null()).then(|| format!("/api/cover/{}", rom["id"]))
}

/// A page of the game, or the platform's when the file belongs to no game.
fn route_of(rom: &Value, page: &str, slug: &str) -> String {
    if !rom["id"].is_null() {
        format!("/game/{}/{page}", rom["id"])
    } else if slug.is_empty() {
        String::new()
    } else {
        format!("/platform/{slug}")
    }
}

fn game_row(rom: &Value) -> Value {
    let title = match text(rom, &["name", "fs_name"]) {
        title if title.is_empty() => "Untitled game".to_string(),
        title => title,
    };
    let platform = text(rom, &PLATFORM_NAME);
    let size = int_of(rom.get("fs_size_bytes"));
    let mut fields = vec![
        field("Platform", &platform),
        field("Size", &human_size(size)),
    ];
    if truthy(&rom["has_multiple_files"]) {
        fields.push(field("Files", "multi-file"));
    }
    if truthy(&rom["has_manual"]) {
        let mut manual = field("Manual", "PDF");
        manual["href"] = json!(format!("/api/media/{}/manual", rom["id"]));
        fields.push(manual);
    }
    Hit {
        kind: "game",
        id: rom["id"].clone(),
        title: &title,
        subtitle: &platform,
        platform: &platform,
        slug: &text(rom, &PLATFORM_SLUG),
        thumb: cover(rom),
        route: format!("/game/{}", rom["id"]),
    }
    .row(fields)
}

fn track_row(track: &Value) -> Value {
    let id = int_of(Some(&track["id"]));
    let title = match text(track, &["title", "file_name"]) {
        title if title.is_empty() => "Untitled track".to_string(),
        title => title,
    };
    let (artist, album) = (text(track, &["artist"]), text(track, &["album", "group"]));
    let seconds = track["duration"].as_f64().unwrap_or(0.0) as i64;
    let length = if seconds > 0 {
        format!("{}:{:02}", seconds / 60, seconds % 60)
    } else {
        String::new()
    };
    let by: Vec<&str> = [artist.as_str(), album.as_str()]
        .into_iter()
        .filter(|part| !part.is_empty())
        .collect();
    let rom = int_of(Some(&track["rom_id"]));
    Hit {
        kind: "soundtrack",
        id: track["id"].clone(),
        title: &title,
        subtitle: &by.join(" · "),
        platform: &text(track, &["platform"]),
        slug: &text(track, &["platform_slug"]),
        thumb: (id > 0).then(|| format!("/api/music/cover/{id}")),
        route: if rom > 0 {
            format!("/game/{rom}/soundtrack")
        } else {
            "/jukebox".to_string()
        },
    }
    .row(vec![
        field("Artist", &artist),
        field("Album", &album),
        field("Length", &length),
        field("Game", &text(track, &["game"])),
    ])
}

fn install_row(entry: &Value, rom: &Value) -> Value {
    let title = match text(rom, &["name"]) {
        title if title.is_empty() => text(entry, &["name", "title"]),
        title => title,
    };
    let platform = match text(rom, &PLATFORM_NAME) {
        platform if platform.is_empty() => text(entry, &["platform_name"]),
        platform => platform,
    };
    let slug = match text(rom, &PLATFORM_SLUG) {
        slug if slug.is_empty() => text(entry, &["platform_slug"]),
        slug => slug,
    };
    let subtitle = if platform.is_empty() {
        "Installed".to_string()
    } else {
        format!("Installed · {platform}")
    };
    Hit {
        kind: "install",
        id: entry["rom_id"].clone(),
        title: &title,
        subtitle: &subtitle,
        platform: &platform,
        slug: &slug,
        thumb: Some(format!("/api/cover/{}", entry["rom_id"])),
        route: "/installed".to_string(),
    }
    .row(vec![
        field("Platform", &platform),
        field("Size", &human_size(int_of(entry.get("size_bytes")))),
        field("Location", &text(entry, &["path"])),
    ])
}

/// A platform whose files are looked through.
struct Place {
    slug: String,
    name: String,
    states: String,
}

fn save_row(save: &Value, rom: &Value, place: &Place) -> Value {
    let file = text(save, &["filename"]);
    let title = match text(rom, &["name"]) {
        title if title.is_empty() => file.clone(),
        title => title,
    };
    let slug = text(rom, &PLATFORM_SLUG);
    Hit {
        kind: "save",
        id: json!(text(save, &["id", "path"])),
        title: &title,
        subtitle: &file,
        platform: &place.name,
        slug: &slug,
        thumb: cover(rom),
        route: route_of(rom, "saves", &slug),
    }
    .row(vec![
        field("Platform", &place.name),
        field("Emulator", &text(save, &["emulator_name", "emulator"])),
        field("Size", &human_size(int_of(save.get("size_bytes")))),
        field("File", &file),
    ])
}

fn state_row(name: &str, path: &str, size: u64, rom: &Value, place: &Place) -> Value {
    let title = match text(rom, &["name"]) {
        title if title.is_empty() => name.to_string(),
        title => title,
    };
    let slug = text(rom, &PLATFORM_SLUG);
    Hit {
        kind: "state",
        id: json!(path),
        title: &title,
        subtitle: name,
        platform: &place.name,
        slug: &slug,
        thumb: cover(rom),
        route: route_of(rom, "states", &slug),
    }
    .row(vec![
        field("Platform", &place.name),
        field("Size", &human_size(size as i64)),
        field("File", name),
    ])
}

fn bios_row(file: &Value, place: &Place) -> Value {
    let name = text(file, &["name"]);
    let path = text(&file["found"], &["path"]);
    let there = !path.is_empty()
        || matches!(
            file["status"].as_str(),
            Some("valid" | "present_unverified")
        );
    Hit {
        kind: "bios",
        id: json!(if path.is_empty() {
            format!("{}:{name}", place.slug)
        } else {
            path
        }),
        title: &name,
        subtitle: &format!("BIOS for {}", place.name),
        platform: &place.name,
        slug: &place.slug,
        thumb: None,
        route: format!("/platform/{}", place.slug),
    }
    .row(vec![
        field("Platform", &place.name),
        field("Status", if there { "present" } else { "missing" }),
        field("File", &name),
    ])
}

// -- the pool -------------------------------------------------------------------

fn cause_of(error: &CommandError) -> Cause {
    match error.extra.get("code").and_then(Value::as_str) {
        Some("emulation_off") => return "emulation_off",
        Some("emulation_not_configured") => return "emulation_not_configured",
        _ => {}
    }
    match (error.romm_status, error.status) {
        // RomM never answered.
        (Some(0), _) => "offline",
        (Some(401 | 403), _) | (None, 401 | 403) => "auth",
        // Not broken: this server, or this computer, has no such thing.
        (Some(404 | 409), _) | (None, 404 | 409) => "unavailable",
        // The stored address cannot even be asked.
        (None, 400) => "not_configured",
        _ => "server_error",
    }
}

/// The visible games of one platform, found by the name their files share.
#[derive(Default)]
struct Names<'a> {
    by_stem: HashMap<String, &'a Value>,
    list: Vec<(String, &'a Value)>,
}

impl<'a> Names<'a> {
    /// The game a save or state belongs to, by the emulators' naming rule.
    fn game(&self, key: &str) -> Option<&'a Value> {
        let key = fold(key);
        if key.is_empty() {
            return None;
        }
        self.by_stem.get(&key).copied().or_else(|| {
            let named = |(stem, _): &&(String, &'a Value)| {
                key.strip_prefix(stem.as_str())
                    .is_some_and(|rest| rest.starts_with('.'))
            };
            self.list.iter().find(named).map(|(_, rom)| *rom)
        })
    }
}

/// Every save-state file below a folder: name, path and size.  Screenshots,
/// the app's own hidden backups and half-written files are none.
fn state_files(folder: &Path, depth: usize, out: &mut Vec<(String, String, u64)>) {
    let Ok(entries) = std::fs::read_dir(folder) else {
        return;
    };
    let mut entries: Vec<_> = entries.flatten().collect();
    entries.sort_by_key(|entry| entry.file_name());
    for entry in entries {
        let name = entry.file_name().to_string_lossy().into_owned();
        let path = entry.path();
        if name.starts_with('.') {
            continue;
        }
        let Ok(meta) = std::fs::metadata(&path) else {
            continue;
        };
        if meta.is_dir() {
            // A link could lead back up.
            if depth > 1 && !path.is_symlink() {
                state_files(&path, depth - 1, out);
            }
            continue;
        }
        let lower = name.to_lowercase();
        let other = [
            ".part", ".tmp", "~", ".entry", ".png", ".jpg", ".jpeg", ".webp",
        ];
        if !other.iter().any(|end| lower.ends_with(end)) {
            out.push((name, path.to_string_lossy().into_owned(), meta.len()));
        }
    }
}

/// A file's hit, the id of its game (0 when it belongs to none) and its path.
type Found = (Value, i64, String);

/// RetroArch keeps the saves of every platform in one folder, so each platform
/// finds all of them.  A file is the save of the platforms that have its game;
/// one with no game is listed once, and under a platform only when no other
/// has it too.
fn once_each(found: Vec<Found>) -> Vec<(Value, i64)> {
    let mut places: HashMap<String, usize> = HashMap::new();
    let mut owned = HashSet::new();
    for (_, rom, path) in found.iter().filter(|row| !row.2.is_empty()) {
        *places.entry(path.clone()).or_default() += 1;
        if *rom != 0 {
            owned.insert(path.clone());
        }
    }
    let mut listed = HashSet::new();
    found
        .into_iter()
        .filter_map(|(mut row, rom, path)| {
            let shared = places.get(&path).is_some_and(|places| *places > 1);
            if rom == 0 && shared {
                if owned.contains(&path) || !listed.insert(path) {
                    return None;
                }
                row["platform"] = json!("");
                row["fields"][0] = field("Platform", "");
            }
            Some((row, rom))
        })
        .collect()
}

/// The hits of one type on one platform.
fn local_rows(
    core: &CoreState,
    kind: &str,
    place: &Place,
    names: &Names,
) -> Result<Vec<Found>, CommandError> {
    let config = core.status.config();
    let nobody = Value::Null;
    let game = |key: &str| names.game(key).unwrap_or(&nobody);
    let list = |value: &Value| value.as_array().cloned().unwrap_or_default();
    Ok(match kind {
        "bios" => {
            let scan = emulation_bios_from(&core.native, config, &place.slug, "")?;
            list(&scan["groups"])
                .iter()
                .flat_map(|group| list(&group["files"]))
                .map(|file| (bios_row(&file, place), 0, String::new()))
                .collect()
        }
        "save" => {
            let scan = emulation_saves_from(&core.native, config, &place.slug, "", false, false)?;
            list(&scan["saves"])
                .iter()
                .map(|save| {
                    let rom = game(&text(save, &["rom_key"]));
                    (
                        save_row(save, rom, place),
                        int_of(rom.get("id")),
                        text(save, &["path"]),
                    )
                })
                .collect()
        }
        _ => {
            let mut files = Vec::new();
            if !place.states.is_empty() {
                state_files(Path::new(&place.states), STATE_DEPTH, &mut files);
            }
            files
                .iter()
                .map(|(name, path, size)| {
                    let rom = game(&splitext(name).0);
                    (
                        state_row(name, path, *size, rom, place),
                        int_of(rom.get("id")),
                        path.clone(),
                    )
                })
                .collect()
        }
    })
}

/// The platforms with a game in view: no other has anything to join to.
fn places(core: &CoreState) -> Result<Vec<Place>, CommandError> {
    let (hidden, allow) = visibility_sets(core.status.config());
    let rows = platforms(core)?;
    let wanted = rows.iter().filter(|row| {
        let [fs_slug, slug, id] = ["fs_slug", "slug", "id"].map(|key| or_empty(row.get(key)));
        row["is_game_platform"] != false
            && int_of(row.get("game_count")) > 0
            && platform_keys_visible(&[&fs_slug, &slug, &id], &hidden, &allow)
    });
    Ok(wanted
        .map(|row| {
            let slug = text(row, &["fs_slug", "slug"]).to_lowercase();
            Place {
                name: match text(row, &["name"]) {
                    name if name.is_empty() => slug.clone(),
                    name => name,
                },
                slug,
                states: text(&row["local"], &["states_root"]),
            }
        })
        .filter(|place| !place.slug.is_empty())
        .collect())
}

/// A reason no local type can be read at all.
fn local_blocker(core: &CoreState) -> Option<Cause> {
    let status = emulation_status_from(&core.native, core.status.config());
    match status["provider"].as_str() {
        Some("emulibrary") => {}
        Some("off") => return Some("emulation_off"),
        _ => return Some("unavailable"),
    }
    let layout = core
        .native
        .emulibrary()
        .and_then(|native| native.call("layout", &json!({})))
        .ok()?;
    // Chosen in the app, or EmuDeck's own folder found without asking.
    let there = truthy(&layout["configured"]) || truthy(&layout["detected"]);
    (!there).then_some("emulation_not_configured")
}

/// Every soundtrack file RomM has, one page after another.
fn tracks(core: &CoreState) -> Result<Vec<Value>, CommandError> {
    let client = active_client(core.status.config())?;
    let mut out: Vec<Value> = Vec::new();
    for _ in 0..TRACK_PAGES {
        // A server may give fewer than asked for.
        let params = json!({"limit": TRACK_LIMIT, "offset": out.len()});
        let answer = client
            .music_track_page("tracks", &music::music_params(&params))
            .map_err(CommandError::from_romm)?;
        let (mut answer, _) = music::track_page(&answer);
        let total = int_of(answer.get("total"));
        let Value::Array(rows) = answer["items"].take() else {
            break;
        };
        let last = rows.is_empty();
        out.extend(rows);
        if last || out.len() as i64 >= total {
            break;
        }
    }
    Ok(out)
}

/// Read every source once.  One that fails is recorded and costs only itself.
fn build(core: &CoreState) -> Pool {
    let mut pool = Pool::default();
    if core.status.config().active_server().is_none() {
        for kind in TYPES {
            pool.unavailable.insert(kind, "not_configured");
        }
        return pool;
    }
    let (games, everything) = match library(core) {
        Ok(library) => (visible(core, &library), library.items.to_vec()),
        Err(error) => {
            pool.unavailable.insert("game", cause_of(&error));
            pool.unavailable.insert("install", cause_of(&error));
            Default::default()
        }
    };
    let games = games.as_slice();

    // Another version of a game is not on the shelf, but can be installed.
    let (hidden, allow) = visibility_sets(core.status.config());
    let installs = core.state.installs();
    let installed: HashSet<i64> = installs
        .iter()
        .map(|entry| int_of(entry.get("rom_id")))
        .collect();
    let favorites = id_set(favorites_from(core, false));
    let by_id: HashMap<i64, (&Value, Tags)> = everything
        .iter()
        .filter(|rom| rom_platform_visible(rom, &hidden, &allow))
        .map(|rom| {
            let id = int_of(rom.get("id"));
            let tags = tags_of(rom, installed.contains(&id), favorites.contains(&id));
            (id, (rom, tags))
        })
        .collect();
    // A file or a track can be filtered by what is known of its game; one
    // that belongs to none, by its platform.
    let with_tags = |row: Value, rom: i64| {
        let tags = match by_id.get(&rom) {
            Some((_, tags)) => tags.clone(),
            None => {
                let mut tags = Tags::default();
                tags[0] = platform_tag(&text(&row, &["platform_slug"]), &text(&row, &["platform"]));
                tags
            }
        };
        (row, tags)
    };
    let rows = games
        .iter()
        .map(|rom| with_tags(game_row(rom), int_of(rom.get("id"))));
    pool.rows.insert("game", rows.collect());
    let rows = installs.iter().filter_map(|entry| {
        let id = int_of(entry.get("rom_id"));
        let (rom, _) = by_id.get(&id)?;
        Some(with_tags(install_row(entry, rom), id))
    });
    pool.rows.insert("install", rows.collect());

    match tracks(core) {
        Ok(tracks) => {
            let rows = tracks
                .iter()
                .map(|row| with_tags(track_row(row), int_of(row.get("rom_id"))));
            pool.rows.insert("soundtrack", rows.collect());
        }
        Err(error) => {
            pool.unavailable.insert("soundtrack", cause_of(&error));
        }
    }

    let found = match local_blocker(core) {
        Some(cause) => Err(cause),
        None => places(core).map_err(|error| cause_of(&error)),
    };
    let places = match found {
        Ok(places) => places,
        Err(cause) => {
            for kind in LOCAL {
                pool.unavailable.insert(kind, cause);
            }
            return pool;
        }
    };
    let mut names: HashMap<String, Names> = HashMap::new();
    for rom in games {
        let names = names
            .entry(text(rom, &PLATFORM_SLUG).to_lowercase())
            .or_default();
        let stem = fold(&splitext(&rom_target_name(rom)).0);
        if !stem.is_empty() {
            names.by_stem.entry(stem.clone()).or_insert(rom);
            names.list.push((stem, rom));
        }
    }
    let no_names = Names::default();
    for kind in LOCAL {
        let mut rows = Vec::new();
        let mut failed = Vec::new();
        for place in &places {
            let names = names.get(&place.slug).unwrap_or(&no_names);
            match local_rows(core, kind, place, names) {
                Ok(found) => rows.extend(found),
                Err(error) => failed.push(cause_of(&error)),
            }
        }
        if let Some(cause) = failed.first() {
            let list = if failed.len() < places.len() {
                &mut pool.partial
            } else {
                &mut pool.unavailable
            };
            list.insert(kind, cause);
        }
        let rows = once_each(rows).into_iter();
        let rows = rows.map(|(row, rom)| with_tags(row, rom));
        pool.rows.insert(kind, rows.collect());
    }
    pool
}

/// The pool, read once however many searches wait for it.
fn pool(core: &CoreState, fresh: bool) -> Arc<Pool> {
    let config = core.status.config();
    let key = json!([
        active_server_id(config),
        config.get()["emulation"],
        visibility_sets(config)
            .0
            .into_iter()
            .collect::<BTreeSet<_>>(),
        visibility_sets(config)
            .1
            .into_iter()
            .collect::<BTreeSet<_>>(),
        core.emulation.generation(),
        core.downloads.bios_done(),
        core.state
            .installs()
            .iter()
            .map(|entry| entry["rom_id"].clone())
            .collect::<Vec<_>>(),
    ])
    .to_string();
    let asked = Instant::now();
    let kept = |newer_than: Option<Instant>| {
        let pool = lock(&core.search.pool);
        let (from, at, pool) = pool.as_ref()?;
        let good = *from == key && at.elapsed() < TTL && newer_than.is_none_or(|then| *at > then);
        good.then(|| pool.clone())
    };
    if !fresh {
        if let Some(pool) = kept(None) {
            return pool;
        }
    }
    let _building = lock(&core.search.building);
    if let Some(pool) = kept(fresh.then_some(asked)) {
        return pool;
    }
    let pool = Arc::new(build(core));
    *lock(&core.search.pool) = Some((key, Instant::now(), pool.clone()));
    pool
}

/// `GET /api/search`.
pub fn search_from(core: &CoreState, query: &Query) -> Result<Value, CommandError> {
    let wanted: Vec<String> = all(query, "types")
        .iter()
        .map(|kind| kind.to_lowercase())
        .collect();
    if let Some(unknown) = wanted.iter().find(|kind| !TYPES.contains(&kind.as_str())) {
        let message = format!(
            "unknown search type: {unknown}. Allowed types: {}.",
            TYPES.join(", ")
        );
        return Err(CommandError::new(400, message));
    }
    let selected = |kind: &str| wanted.is_empty() || wanted.iter().any(|want| want == kind);
    let filters = Filters::parse(query, Some(&["q", "types", "limit", "fresh", "facets"]))?;
    let limit = number(query, "limit", 20, 1, 100);
    let asked = first(query, "q");
    let term = fold(asked);
    let mut out = json!({
        "query": asked, "total": 0, "groups": [], "counts": {}, "unavailable": {},
        "partial": {}, "reason": "", "source": "local",
    });
    let kinds = TYPES.iter().filter(|kind| selected(kind));
    if term.chars().count() < 2 {
        for kind in kinds {
            out["counts"][kind] = json!(0);
        }
        out["reason"] = json!("query too short");
        return Ok(out);
    }
    let pool = pool(core, flag(query, "fresh"));
    let mut total = Some(0);
    let mut groups = Vec::new();
    let mut counter = filters.counter();
    let mut floor = false;
    for kind in kinds {
        let rows = pool.rows.get(kind).map(Vec::as_slice).unwrap_or_default();
        let mut hits: Vec<(i64, String, String, Value)> = rows
            .iter()
            .filter_map(|(row, tags)| {
                let ranked = rank(&term, row);
                if !counter.keep(tags, ranked.is_some()) {
                    return None;
                }
                let (score, matched) = ranked?;
                let mut hit = row.clone();
                hit["score"] = json!(score);
                hit["matched_field"] = json!(matched);
                hit["unavailable"] = Value::Null;
                let title = fold(row["title"].as_str().unwrap_or(""));
                Some((-score, title, or_empty(row.get("id")), hit))
            })
            .collect();
        hits.sort_by(|a, b| (a.0, &a.1, &a.2).cmp(&(b.0, &b.1, &b.2)));
        // Some rows could not be read, so this would be a floor, not a count.
        let complete = !pool.partial.contains_key(kind) && !pool.unavailable.contains_key(kind);
        let count = complete.then_some(hits.len());
        total = total.zip(count).map(|(total, count)| total + count);
        out["counts"][kind] = json!(count);
        for (list, name) in [
            (&pool.unavailable, "unavailable"),
            (&pool.partial, "partial"),
        ] {
            if let Some(cause) = list.get(kind) {
                // A type there is none of here hides no rows.
                floor |= !NOTHING_HERE.contains(cause);
                out[name][kind] = json!(cause);
            }
        }
        if !hits.is_empty() {
            let items: Vec<Value> = hits.into_iter().take(limit).map(|hit| hit.3).collect();
            groups.push(json!({"type": kind, "count": count, "items": items}));
        }
    }
    out["total"] = json!(total);
    out["groups"] = json!(groups);
    if !filters.idle() {
        out["facets"] = counter.facets(floor);
    }
    Ok(out)
}

#[tauri::command]
pub async fn core_search(
    core: tauri::State<'_, Arc<CoreState>>,
    query: Query,
) -> Result<Value, CommandError> {
    away(core, move |core| search_from(core, &query)).await
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::commands::core::tests::{core_for, stub_log, temp_dir};

    fn query(text: &str) -> Query {
        let url = reqwest::Url::parse(&format!("http://x/?{text}")).unwrap();
        url.query_pairs().into_owned().collect()
    }

    #[test]
    fn a_title_outranks_the_rest_and_a_word_start_outranks_its_middle() {
        let row = json!({"title": "Chrono  Trigger", "subtitle": "a.srm", "platform": "SNES"});
        let rank = |term: &str| rank(&fold(term), &row);
        assert_eq!(rank("CHRONO t"), Some((100, "title")));
        assert_eq!(rank("trig"), Some((80, "title")));
        assert_eq!(rank("rigger"), Some((60, "title")));
        assert_eq!(rank("srm"), Some((40, "subtitle")));
        assert_eq!(rank("snes"), Some((20, "platform")));
        assert_eq!(rank("zelda"), None);
        assert_eq!(human_size(1536), "1.5 KB");
    }

    #[test]
    fn a_source_that_fails_is_named_and_the_others_still_answer() {
        let game = json!({"id": 1, "name": "Beta", "platform_fs_slug": "nes"});
        let (url, log) = stub_log(vec![(404, json!({"detail": "no"}))]);
        let mut core = core_for(&temp_dir("search"), &url);
        core.cache_dir = temp_dir("search-cache");
        let id = active_server_id(core.status.config());
        core.shelf.put(&id, vec![game]);
        let off = json!({"emulation": {"enabled": false}});
        core.status.config().update(&off).unwrap();
        let answer = search_from(&core, &query("q=bet")).unwrap();
        assert_eq!(answer["groups"][0]["items"][0]["route"], "/game/1");
        assert_eq!(answer["counts"]["game"], 1);
        assert_eq!(answer["unavailable"]["soundtrack"], "unavailable");
        assert_eq!(answer["unavailable"]["save"], "emulation_off");
        assert_eq!(answer["total"], Value::Null);
        let before = log.lock().unwrap().len();
        let answer = search_from(&core, &query("q=beta&types=game")).unwrap();
        assert_eq!(answer["total"], 1);
        assert_eq!(log.lock().unwrap().len(), before, "the pool is kept");
        assert_eq!(
            search_from(&core, &query("q=b")).unwrap()["reason"],
            "query too short"
        );
        assert_eq!(
            search_from(&core, &query("q=beta&types=film"))
                .unwrap_err()
                .status,
            400
        );
    }

    /// A core whose library is these games, with no emulators and no music.
    fn searching(name: &str, games: Vec<Value>) -> (CoreState, Arc<Mutex<Vec<String>>>) {
        let (url, log) = stub_log(vec![(404, json!({"detail": "no"})); 4]);
        let mut core = core_for(&temp_dir(name), &url);
        core.cache_dir = temp_dir(&format!("{name}-cache"));
        core.shelf
            .put(&active_server_id(core.status.config()), games);
        let off = json!({"emulation": {"enabled": false}});
        core.status.config().update(&off).unwrap();
        (core, log)
    }

    #[test]
    fn a_filter_narrows_the_hits_and_reads_nothing_again() {
        let game = |id: i64, slug: &str, genre: &str| {
            json!({"id": id, "name": format!("Beta {id}"), "platform_fs_slug": slug,
                   "metadatum": {"genres": [genre]}})
        };
        let games = vec![
            game(1, "nes", "RPG"),
            game(2, "nes", "Puzzle"),
            game(3, "snes", "RPG"),
        ];
        let (core, log) = searching("search-filters", games);
        assert_eq!(
            search_from(&core, &query("q=beta")).unwrap()["counts"]["game"],
            3
        );
        assert!(search_from(&core, &query("q=beta"))
            .unwrap()
            .get("facets")
            .is_none());
        let before = log.lock().unwrap().len();
        let text = "q=beta&platform=nes&genre=rpg&facets=platform,genre";
        let answer = search_from(&core, &query(text)).unwrap();
        assert_eq!(answer["counts"]["game"], 1);
        assert_eq!(answer["groups"][0]["items"][0]["id"], 1);
        let platforms = &answer["facets"]["platform"];
        // No music and no emulator manager: nothing is hidden by that.
        assert_eq!(platforms["partial"], false);
        assert_eq!(platforms["values"][0]["count"], 1);
        assert_eq!(platforms["values"].as_array().unwrap().len(), 2);
        assert_eq!(log.lock().unwrap().len(), before);
        let error = search_from(&core, &query("q=beta&platfrom=nes")).unwrap_err();
        assert_eq!(error.status, 400);
    }

    /// `cargo test --release -- --ignored --nocapture facets_over`
    #[test]
    #[ignore = "a measurement"]
    fn facets_over_ten_thousand_games() {
        let games = (0..10_000).map(|id| {
            json!({"id": id, "name": format!("Game of number {id}"),
                   "platform_fs_slug": format!("p{}", id % 40), "regions": ["USA"],
                   "metadatum": {"genres": [format!("G{}", id % 25)], "companies": [format!("C{}", id % 900)]}})
        });
        let (core, _) = searching("search-scale", games.collect());
        let text = "q=game&platform=p1,p2&facets=platform,genre,region,company,installed";
        search_from(&core, &query(text)).unwrap();
        let mut took: Vec<_> = (0..100)
            .map(|_| {
                let at = Instant::now();
                search_from(&core, &query(text)).unwrap();
                at.elapsed()
            })
            .collect();
        took.sort();
        println!("p50 {:?}, p95 {:?}", took[50], took[95]);
        assert!(took[95] < Duration::from_millis(200));
    }

    #[test]
    fn every_page_of_tracks_is_read() {
        let page = |id: i64| {
            (
                200,
                json!({"items": [{"id": id, "title": "T"}], "total": 2}),
            )
        };
        let (url, log) = stub_log(vec![page(1), page(2), page(3)]);
        let core = core_for(&temp_dir("search-tracks"), &url);
        assert_eq!(tracks(&core).unwrap().len(), 2);
        assert!(log.lock().unwrap()[1].contains("offset=1"));
    }

    #[test]
    fn a_folder_platforms_share_lists_each_file_once() {
        let found = |platform: &str, rom: i64, path: &str| {
            let row = json!({"platform": platform, "fields": [field("Platform", platform)]});
            (row, rom, path.to_string())
        };
        let rows = once_each(vec![
            found("SNES", 0, "banjo.srm"),
            found("N64", 7, "banjo.srm"),
            found("GBA", 0, "banjo.srm"),
            found("SNES", 0, "lost.srm"),
            found("N64", 0, "lost.srm"),
            found("PS2", 0, "card.ps2"),
            found("PS2", 0, ""),
            found("PS1", 0, ""),
        ]);
        let said: Vec<_> = rows
            .iter()
            .map(|(row, rom)| (row["platform"].as_str().unwrap(), *rom))
            .collect();
        let expected = [("N64", 7), ("", 0), ("PS2", 0), ("PS2", 0), ("PS1", 0)];
        assert_eq!(said, expected);
        assert_eq!(rows[1].0["fields"][0]["state"], "none");
    }

    #[test]
    fn files_join_their_game_by_name() {
        let (usa, other) = (json!({"id": 1}), json!({"id": 2}));
        let names = Names {
            by_stem: HashMap::from([("game (usa)".to_string(), &usa)]),
            list: vec![("game".into(), &other), ("game (usa)".into(), &usa)],
        };
        assert_eq!(names.game("Game (USA)"), Some(&usa));
        assert_eq!(names.game("Game (USA).state"), Some(&usa));
        assert_eq!(names.game("Game (Europe)"), None);
        let folder = temp_dir("search-states");
        std::fs::create_dir_all(folder.join("core/.backup")).unwrap();
        for name in [
            "core/a.state",
            "core/a.state.png",
            "core/.backup/a.state",
            "b.tmp",
        ] {
            std::fs::write(folder.join(name), "x").unwrap();
        }
        let mut files = Vec::new();
        state_files(&folder, STATE_DEPTH, &mut files);
        let found: Vec<&str> = files.iter().map(|file| file.0.as_str()).collect();
        assert_eq!(found, ["a.state"]);
    }
}
