//! The platform list with each platform's folder and emulator on this
//! computer, the game folder layout, and the game page's detail.

use std::collections::HashMap;
use std::path::Path;
use std::sync::{Arc, Mutex, MutexGuard, PoisonError};
use std::time::{Duration, Instant};

use serde_json::{json, Value};

use super::core::{
    active_client, active_server_id, emulation_status_from, fetch_detail_rom, int_of, is_rom_file,
    or_empty, rom_media_payload, visibility_sets, CommandError, CoreState,
};
use super::emulation::{away, platform_mapping, public_mapping, refusal};
use super::shelf::{library, rows_for};
use crate::domain::config::truthy;
use crate::domain::library::{platform_keys_visible, release_year};
use crate::domain::naming::rom_target_name;
use crate::domain::romm::RomMError;
use crate::domain::{hardware, highscores, launching};

const PLATFORMS_TTL: Duration = Duration::from_secs(300);
/// RomM folders that hold tools, not games.
const TOOL_PLATFORMS: [&str; 3] = ["emulators", "cloud", "remoteplay"];
const SLUG_MAX: usize = 100;
const NAME_MAX: usize = 400;

#[derive(Default)]
pub struct PlatformsState {
    copy: Mutex<Option<Copy>>,
    building: Mutex<()>,
}

#[derive(Clone)]
struct Copy {
    /// What the rows were built from: the server, the emulator settings and
    /// the last change to the emulators here.
    key: String,
    at: Instant,
    rows: Arc<Vec<Value>>,
}

fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

pub(super) fn copy_key(core: &CoreState) -> String {
    let config = core.status.config();
    let url = config.active_server().map(|server| server["url"].clone());
    json!([
        active_server_id(config),
        url,
        config.get()["emulation"],
        core.emulation.generation(),
        core.downloads.bios_done(),
    ])
    .to_string()
}

impl PlatformsState {
    fn kept(&self, key: &str) -> Option<Copy> {
        lock(&self.copy).clone().filter(|copy| copy.key == key)
    }

    #[cfg(test)]
    pub fn put(&self, key: String, rows: Vec<Value>) {
        *lock(&self.copy) = Some(Copy {
            key,
            at: Instant::now(),
            rows: Arc::new(rows),
        });
    }

    pub fn forget(&self) {
        *lock(&self.copy) = None;
    }
}

fn slug_of(platform: &Value) -> String {
    match or_empty(platform.get("fs_slug")) {
        slug if slug.is_empty() => or_empty(platform.get("slug")),
        slug => slug,
    }
}

fn name_of(platform: &Value, slug: &str) -> String {
    ["display_name", "name"]
        .iter()
        .map(|key| or_empty(platform.get(*key)))
        .find(|name| !name.is_empty())
        .unwrap_or_else(|| slug.to_string())
}

/// The rows that take long to make: RomM's list, and EmuLibrary's answer for
/// each platform.
fn build(core: &CoreState) -> Result<Vec<Value>, CommandError> {
    let config = core.status.config();
    let raw = active_client(config)?
        .platforms()
        .map_err(CommandError::from_romm)?;
    let provider = or_empty(emulation_status_from(&core.native, config).get("provider"));
    let enabled = provider == "emulibrary";
    let mut rows: Vec<Value> = raw
        .into_iter()
        .filter(Value::is_object)
        .map(|mut platform| {
            let slug = slug_of(&platform);
            let mapping = enabled
                .then(|| platform_mapping(&core.native, config, &slug, None))
                .and_then(|answer| {
                    answer.unwrap_or_else(|error| {
                        println!("rommarcade: EmuLibrary mapping failed for {slug}: {error}");
                        None
                    })
                })
                // The catalogue is narrower than RomM's: such a row offers no
                // emulator instead of a Play button that cannot work.
                .unwrap_or_else(|| {
                    json!({"platform": slug, "source": if enabled { "emulibrary" } else { "disabled" }})
                });
            let mut local = public_mapping(&mapping, enabled);
            local["provider"] = json!(provider);
            local["launch_provider"] = json!(provider);
            let launcher = or_empty(mapping.get("launcher"));
            local["fullscreen_flag"] = json!(!launching::flags_for(&launcher).is_empty());
            let logo = truthy(&platform["url_logo"])
                .then(|| format!("/api/platform-logo/{}", int_of(platform.get("id"))));
            platform["logo_url"] = json!(logo.unwrap_or_default());
            platform["logo_normalized"] = json!(true);
            platform["is_game_platform"] =
                json!(!TOOL_PLATFORMS.contains(&slug.to_lowercase().as_str()));
            platform["local"] = local;
            platform
        })
        .collect();
    rows.sort_by_cached_key(|platform| name_of(platform, "").to_lowercase());
    Ok(rows)
}

fn refresh(core: &CoreState, newer_than: Option<Instant>) -> Result<Arc<Vec<Value>>, CommandError> {
    let _building = lock(&core.platforms.building);
    let key = copy_key(core);
    if let Some(copy) = core.platforms.kept(&key) {
        if newer_than.is_none_or(|at| copy.at > at) && copy.at.elapsed() < PLATFORMS_TTL {
            return Ok(copy.rows);
        }
    }
    let rows = Arc::new(build(core)?);
    *lock(&core.platforms.copy) = Some(Copy {
        key,
        at: Instant::now(),
        rows: rows.clone(),
    });
    Ok(rows)
}

/// Every platform of the active server.  An old list is better than waiting;
/// `refresh_old` replaces it.
pub fn platforms(core: &CoreState) -> Result<Vec<Value>, CommandError> {
    if core.status.config().active_server().is_none() {
        return Ok(Vec::new());
    }
    let rows = match core.platforms.kept(&copy_key(core)) {
        Some(copy) => copy.rows,
        None => refresh(core, None)?,
    };
    // What changes without EmuLibrary is read each time.
    let mut installs: HashMap<String, usize> = HashMap::new();
    for entry in core.state.installs() {
        *installs.entry(or_empty(entry.get("platform"))).or_default() += 1;
    }
    let games = core.shelf.counts(&active_server_id(core.status.config()));
    let mut rows = Vec::clone(&rows);
    for platform in &mut rows {
        let slug = slug_of(platform);
        let total = int_of(platform.get("rom_count"));
        platform["game_count"] = json!(games
            .as_ref()
            .and_then(|games| games.get(&slug).copied())
            .unwrap_or(total));
        let local = &mut platform["local"];
        let count = [or_empty(local.get("platform")), slug]
            .iter()
            .find_map(|key| installs.get(key).copied());
        local["installed_count"] = json!(count.unwrap_or(0));
        let path = or_empty(local.get("path"));
        let exists = !path.is_empty() && Path::new(&path).is_dir();
        local["exists"] = json!(exists);
        local["ready"] = json!(exists && truthy(&local["launcher"]));
    }
    Ok(rows)
}

/// Replace a list that got old, and read the library if nothing has yet: the
/// exact game counts come from it.
fn refresh_old(core: &Arc<CoreState>) {
    let kept = core.platforms.kept(&copy_key(core));
    let old = kept.filter(|copy| copy.at.elapsed() >= PLATFORMS_TTL);
    let counted = core
        .shelf
        .counts(&active_server_id(core.status.config()))
        .is_some();
    if (old.is_none() && counted) || core.status.config().active_server().is_none() {
        return;
    }
    let core = core.clone();
    std::thread::spawn(move || {
        if let Some(copy) = old {
            let _ = refresh(&core, Some(copy.at));
        }
        if !counted {
            let _ = library(&core);
        }
    });
}

/// `GET /api/platforms`; `all` adds the hidden ones, flagged, for the settings.
pub fn platforms_from(core: &CoreState, all: bool) -> Result<Value, CommandError> {
    let (hidden, allow) = visibility_sets(core.status.config());
    let config = core.status.config().get();
    let tier = hardware::effective_tier(&or_empty(config.pointer("/hardware/tier")));
    let mut rows = platforms(core)?;
    let keys = |platform: &Value| ["fs_slug", "slug", "id"].map(|key| or_empty(platform.get(key)));
    let shown = |platform: &Value| {
        let [fs_slug, slug, id] = keys(platform);
        platform_keys_visible(&[&fs_slug, &slug, &id], &hidden, &allow)
    };
    if all {
        for platform in &mut rows {
            let needs = hardware::platform_tier(&keys(platform));
            platform["hidden"] = json!(!shown(platform));
            platform["required_tier"] = json!(needs);
            platform["too_heavy"] = json!(hardware::too_heavy(needs, tier));
        }
    } else {
        rows.retain(shown);
    }
    Ok(json!({"platforms": rows}))
}

fn platform_error(error: RomMError, action: &str, scope: &str) -> CommandError {
    match error.status {
        403 => CommandError::new(
            403,
            format!(
                "RomM refused to {action}: this client token needs the {scope} scope. \
                 Re-pair RomMArcade, or create a token with that scope in RomM."
            ),
        ),
        404 => CommandError::new(
            409,
            "This RomM server does not offer adding platforms from the API. \
             RomM 5.4 or newer is needed.",
        ),
        0 => CommandError::new(502, error.message),
        status => CommandError::new(status, error.message),
    }
}

fn is_slug(text: &str) -> bool {
    text.split('-').all(|word| {
        !word.is_empty()
            && word
                .bytes()
                .all(|byte| byte.is_ascii_lowercase() || byte.is_ascii_digit())
    })
}

/// `POST /api/platforms`: RomM makes the folder and scans it before it
/// answers; the display name is a write of its own.
pub fn add_platform_from(core: &CoreState, body: &Value) -> Result<Value, CommandError> {
    let refuse = |message: String| Err(CommandError::new(400, message));
    if core.status.config().active_server().is_none() {
        return refuse("No RomM server is configured.".into());
    }
    let slug = or_empty(body.get("fs_slug")).trim().to_string();
    let name = or_empty(body.get("custom_name")).trim().to_string();
    if slug.is_empty() {
        return refuse("Choose a platform, or type a folder name for a custom one.".into());
    }
    if slug.len() > SLUG_MAX {
        return refuse(format!(
            "A platform folder name is {SLUG_MAX} characters or fewer."
        ));
    }
    if !is_slug(&slug) {
        return refuse(
            "Use lowercase letters, numbers and dashes for the folder name, \
             like my-homebrew-console."
                .into(),
        );
    }
    if TOOL_PLATFORMS.contains(&slug.as_str()) {
        return refuse(format!(
            "'{slug}' is reserved by RomMArcade for its own tool folder."
        ));
    }
    if name.chars().count() > NAME_MAX {
        return refuse(format!("A display name is {NAME_MAX} characters or fewer."));
    }
    let client = active_client(core.status.config())?;
    let current = client
        .platforms()
        .map_err(|error| platform_error(error, "read the platform list", "platforms.read"))?;
    let taken = |platform: &Value| {
        ["fs_slug", "slug"]
            .iter()
            .any(|key| or_empty(platform.get(*key)).to_lowercase() == slug)
    };
    if current.iter().any(taken) {
        return Err(CommandError::new(
            409,
            format!("RomM already has a '{slug}' platform."),
        ));
    }
    let minutes = Some(Duration::from_secs(120));
    let body = json!({"fs_slug": slug});
    let mut created = client
        .json("POST", "/api/platforms", &[], Some(&body), minutes)
        .map_err(|error| platform_error(error, "add the platform", "platforms.write"))?;
    core.emulation.changed();
    core.shelf.forget();
    if !created.as_object().is_some_and(|row| !row.is_empty()) {
        return Err(CommandError::new(
            502,
            "RomM accepted the platform but did not return it.",
        ));
    }
    let mut warning = String::new();
    if !name.is_empty() {
        let id = int_of(created.get("id"));
        let renamed = if id > 0 {
            let body = json!({"custom_name": name});
            client
                .json(
                    "PUT",
                    &format!("/api/platforms/{id}"),
                    &[],
                    Some(&body),
                    None,
                )
                .map_err(|error| format!("RomM would not save its display name: {}", error.message))
        } else {
            Err("RomM did not return an id to name it.".to_string())
        };
        match renamed {
            Ok(row) if truthy(&row) => created = row,
            Ok(_) => {}
            Err(error) => warning = format!("The platform was added, but {error}"),
        }
    }
    let logo = truthy(&created["url_logo"])
        .then(|| format!("/api/platform-logo/{}", int_of(created.get("id"))));
    created["logo_url"] = json!(logo.unwrap_or_default());
    created["game_count"] = json!(int_of(created.get("rom_count")));
    created["is_game_platform"] = json!(true);
    Ok(json!({"platform": created, "warning": warning}))
}

// -- the game folder layout ---------------------------------------------------

/// `GET /api/library`: EmuLibrary's layout, with one row per platform that has
/// games.
pub fn library_from(core: &CoreState) -> Value {
    let layout = core
        .native
        .emulibrary()
        .and_then(|native| native.call("layout", &json!({})));
    let layout = match layout {
        Ok(layout) => layout,
        // The setup page must still draw.
        Err(error) => {
            return json!({
                "configured": false, "error": error.message, "root": "", "roms_root": "",
                "bios_root": "", "exists": false, "preset": "", "presets": [], "platforms": [],
                "mapped": 0,
            })
        }
    };
    // The exact counts: this page decides which folders to make.
    if core.status.config().active_server().is_some() {
        let _ = library(core);
    }
    let mut rows = Vec::new();
    for platform in platforms(core).unwrap_or_default() {
        let slug = slug_of(&platform);
        let games = int_of(platform.get("game_count"));
        if platform["is_game_platform"] == false || games <= 0 || slug.is_empty() {
            continue;
        }
        let local = &platform["local"];
        let folder = or_empty(local.get("dir"));
        rows.push(json!({
            "platform": slug,
            "name": name_of(&platform, &slug),
            "games": games,
            "folder": if folder.is_empty() { &slug } else { &folder },
            "dir": folder,
            "path": local["path"],
            "exists": local["exists"],
        }));
    }
    // EmuDeck's tree is made by EmuDeck, not chosen here.
    let presets: Vec<&Value> = layout["presets"]
        .as_array()
        .into_iter()
        .flatten()
        .filter(|preset| preset["id"] != "emudeck")
        .collect();
    let mut out = json!({
        "presets": presets,
        "mapped": rows.iter().filter(|row| row["exists"] == true).count(),
        "platforms": rows,
    });
    for key in [
        "preset",
        "requested_preset",
        "naming",
        "root",
        "roms_root",
        "bios_root",
    ] {
        out[key] = json!(or_empty(layout.get(key)));
    }
    for key in ["configured", "exists"] {
        out[key] = json!(truthy(&layout[key]));
    }
    out
}

/// `POST /api/library`: choose the layout, and make a folder per platform.
pub fn save_library_from(core: &CoreState, body: &Value) -> Result<Value, CommandError> {
    let text = |key: &str| or_empty(body.get(key)).trim().to_string();
    let mode = [text("mode"), text("preset")]
        .into_iter()
        .find(|mode| !mode.is_empty())
        .unwrap_or_default()
        .to_lowercase();
    if matches!(mode.as_str(), "" | "none" | "later" | "skip") {
        return Ok(json!({"library": library_from(core), "created": []}));
    }
    let create = body.get("create").is_none_or(truthy);
    let mut request = json!({"preset": mode, "create": create});
    if !text("root").is_empty() {
        request["root"] = json!(text("root"));
    }
    let layout = core
        .native
        .emulibrary()
        .map_err(|error| CommandError::new(409, error.message))?
        .call("layout.set", &request)
        .map_err(|error| refusal(error, "save the layout"))?;
    core.emulation.changed();
    let mut created: Vec<String> = layout["created"]
        .as_array()
        .into_iter()
        .flatten()
        .map(|path| or_empty(Some(path)))
        .collect();
    if create {
        for platform in platforms(core).unwrap_or_default() {
            let path = or_empty(platform["local"].get("path"));
            let path = Path::new(&path);
            if platform["is_game_platform"] == false || path.as_os_str().is_empty() || path.is_dir()
            {
                continue;
            }
            match std::fs::create_dir_all(path) {
                Ok(()) => created.extend(
                    path.file_name()
                        .map(|name| name.to_string_lossy().into_owned()),
                ),
                Err(error) => println!("rommarcade: could not create {}: {error}", path.display()),
            }
        }
    }
    Ok(json!({"library": library_from(core), "created": created}))
}

// -- the game page --------------------------------------------------------------

fn list<'a>(row: &'a Value, key: &str) -> impl Iterator<Item = &'a Value> {
    row[key].as_array().into_iter().flatten()
}

fn hash_of(row: &Value, key: &str) -> String {
    or_empty(row.get(key)).trim().to_lowercase()
}

/// The ROM databases RomM's scan found this game's hashes in.  RomM keeps the
/// answer on the game, not on a file.
fn verified_by(rom: &Value) -> Vec<&'static str> {
    const DATABASES: [(&str, &[&str]); 7] = [
        ("TOSEC", &["tosec_match"]),
        ("No-Intro", &["nointro_match"]),
        ("Redump", &["redump_match", "mame_redump_match"]),
        ("MAME", &["mame_arcade_match", "mame_mess_match"]),
        ("FBNeo", &["fbneo_match"]),
        ("WHDLoad", &["whdload_match"]),
        ("PureDOS", &["puredos_match"]),
    ];
    let flags = &rom["hasheous_metadata"];
    let mut out: Vec<&str> = DATABASES
        .iter()
        .filter(|(_, keys)| keys.iter().any(|key| truthy(&flags[*key])))
        .map(|(label, _)| *label)
        .collect();
    let retro = ["merged_ra_metadata", "ra_metadata"]
        .iter()
        .map(|key| &rom[*key])
        .find(|meta| truthy(meta))
        .unwrap_or(&Value::Null);
    if truthy(&flags["ra_match"]) || truthy(&retro["hash_match"]) {
        out.push("RetroAchievements");
    }
    out
}

/// The hashes a ROM database would hold for a file: a CHD's disc data, an
/// archive's largest member, else the file's own bytes.
fn lookup_hashes(file: &Value) -> Vec<String> {
    let chd = hash_of(file, "chd_sha1_hash");
    if !chd.is_empty() {
        return vec![chd];
    }
    let mut source = file;
    // The first of equals, as RomM picks it.
    for member in list(file, "archive_members").filter(|member| member.is_object()) {
        if std::ptr::eq(source, file) || int_of(member.get("size")) > int_of(source.get("size")) {
            source = member;
        }
    }
    ["crc_hash", "md5_hash", "sha1_hash"]
        .iter()
        .map(|key| hash_of(source, key))
        .filter(|hash| !hash.is_empty())
        .collect()
}

/// The page's file rows.  A row carries the database check when its own hashes
/// are the ones that matched; when none can be told apart, all the game's
/// files do.  Manuals and music are never checked, and say nothing.
fn detail_files(rom: &Value) -> Vec<Value> {
    let databases = verified_by(rom);
    let game: Vec<String> = ["crc_hash", "md5_hash", "sha1_hash", "ra_hash"]
        .iter()
        .map(|key| hash_of(rom, key))
        .filter(|hash| !hash.is_empty())
        .collect();
    let files: Vec<&Value> = list(rom, "files").filter(|file| file.is_object()).collect();
    let matches = |file: &Value| lookup_hashes(file).iter().any(|hash| game.contains(hash));
    let roms = files.iter().filter(|file| is_rom_file(file)).count();
    let any = files.iter().any(|file| is_rom_file(file) && matches(file));
    files
        .iter()
        .map(|file| {
            let is_rom = is_rom_file(file);
            let verified = is_rom && !databases.is_empty() && (!any || matches(file));
            let mut hashes = json!({});
            for (key, field) in [
                ("crc", "crc_hash"),
                ("md5", "md5_hash"),
                ("sha1", "sha1_hash"),
                ("ra", "ra_hash"),
                ("chd_sha1", "chd_sha1_hash"),
            ] {
                let hash = hash_of(file, field);
                if !hash.is_empty() {
                    hashes[key] = json!(hash);
                }
            }
            let members: Vec<String> = list(file, "archive_members")
                .map(|member| {
                    if member.is_object() {
                        &member["name"]
                    } else {
                        member
                    }
                })
                .map(|name| or_empty(Some(name)))
                .filter(|name| !name.is_empty())
                .collect();
            let category = or_empty(file.get("category"));
            json!({
                "id": file["id"],
                "file_name": file["file_name"],
                "size": file["file_size_bytes"],
                "is_top_level": file["is_top_level"],
                "category": if category.is_empty() { "game" } else { &category },
                "missing_from_fs": truthy(&file["missing_from_fs"]),
                "archive_members": members,
                "hashes": hashes,
                "is_rom": is_rom,
                "verified": verified,
                "verified_by": if verified { databases.clone() } else { Vec::new() },
                // Removing this file removes the game.
                "last_rom": is_rom && roms <= 1,
            })
        })
        .collect()
}

/// The ratings with their category, which only the provider's own rows have.
/// A rating typed into RomM reads "CATEGORY:RATING".
fn age_ratings(rom: &Value) -> Vec<Value> {
    let mut known: Vec<&Value> = ["igdb_metadata", "ss_metadata"]
        .iter()
        .flat_map(|key| list(&rom[*key], "age_ratings"))
        .collect();
    let text = |row: &Value, key: &str| or_empty(row.get(key)).trim().to_string();
    list(&rom["metadatum"], "age_ratings")
        .map(|entry| or_empty(Some(entry)).trim().to_string())
        .filter(|entry| !entry.is_empty())
        .map(|entry| {
            let (category, rating) = if let Some((category, rating)) = entry.split_once(':') {
                (category.trim().to_string(), rating.trim().to_string())
            } else {
                let found = known.iter().position(|row| text(row, "rating") == entry);
                let category = found.map(|index| text(known.remove(index), "category"));
                (category.unwrap_or_default(), entry)
            };
            let label = if category.is_empty() {
                rating.clone()
            } else {
                format!("{category}: {rating}")
            };
            json!({"rating": rating, "category": category, "label": label})
        })
        .collect()
}

/// The platform's own folder, when a patched game can be saved there.
fn game_folder(mapping: &Value) -> String {
    let path = or_empty(mapping.get("path"));
    let folder = Path::new(&path);
    if !folder.is_absolute() || !folder.is_dir() {
        return String::new();
    }
    #[cfg(unix)]
    let writable = std::ffi::CString::new(path.as_bytes())
        // SAFETY: a valid C string that outlives the call.
        .is_ok_and(|path| unsafe { libc::access(path.as_ptr(), libc::W_OK) } == 0);
    #[cfg(not(unix))]
    let writable = true;
    if writable {
        path
    } else {
        String::new()
    }
}

/// `GET /api/roms/{id}`.
pub fn rom_from(core: &CoreState, rom_id: i64) -> Result<Value, CommandError> {
    let client = active_client(core.status.config())?;
    let mut rom = fetch_detail_rom(core, &client, rom_id)?;
    // The other versions of a game are worked out from the whole library.
    if let Some(row) = library(core)?
        .items
        .iter()
        .find(|row| int_of(row.get("id")) == rom_id)
    {
        for key in ["version_count", "versions", "hidden_sibling", "version_of"] {
            if let Some(value) = row.get(key).filter(|value| !value.is_null()) {
                rom[key] = value.clone();
            }
        }
    }
    let mut out = rows_for(core, &[&rom])?.remove(0);
    let meta = &rom["metadatum"];
    for (key, field) in [
        ("companies", "companies"),
        ("developers", "developers"),
        ("publishers", "publishers"),
        ("franchises", "franchises"),
        ("meta_collections", "collections"),
        ("game_modes", "game_modes"),
    ] {
        let value = Some(&meta[field]).filter(|value| truthy(value));
        out[key] = value.cloned().unwrap_or(json!([]));
    }
    let players = Some(&meta["player_count"]).filter(|value| truthy(value));
    out["players"] = players.cloned().unwrap_or(json!(""));
    out["summary"] = json!(or_empty(rom.get("summary")));
    out["release_year"] = json!(release_year(&rom));
    out["age_ratings"] = json!(age_ratings(&rom));
    let mut hltb = json!({});
    for key in [
        "main_story",
        "main_plus_extra",
        "completionist",
        "all_styles",
    ] {
        for key in [key.to_string(), format!("{key}_count")] {
            let value = &rom["hltb_metadata"][&key];
            if !value.is_null() {
                hltb[&key] = value.clone();
            }
        }
    }
    out["hltb"] = hltb;
    out["similar_igdb"] = list(&rom["igdb_metadata"], "similar_games")
        .filter(|game| game.is_object())
        .map(|game| {
            json!({
                "igdb_id": int_of(game.get("id")),
                "name": or_empty(game.get("name")),
                "slug": or_empty(game.get("slug")),
                "cover_url": or_empty(game.get("cover_url")),
            })
        })
        .collect();
    out["patch_folder"] = json!(game_folder(&out["mapping"]));
    let shots: Vec<&str> = list(&rom, "merged_screenshots")
        .filter_map(|shot| {
            if shot.is_object() {
                &shot["path"]
            } else {
                shot
            }
            .as_str()
        })
        .filter(|path| !path.is_empty())
        .collect();
    out["screenshots"] = json!(shots);
    let heroes = crate::front::media::hero_candidates(&rom);
    let (hero, source) = match heroes.first() {
        Some((source, _)) => (format!("/api/hero/{rom_id}"), *source),
        None if truthy(&out["cover"]) => (String::new(), "cover"),
        None => (String::new(), ""),
    };
    out["hero"] = json!(hero);
    out["hero_source"] = json!(source);
    let video = crate::front::media::video_of(&rom).map(|_| format!("/api/video/{rom_id}"));
    out["video"] = json!(video.unwrap_or_default());
    out["files"] = json!(detail_files(&rom));
    out["target_name"] = json!(rom_target_name(&rom));
    out["media"] = rom_media_payload(&rom);
    for key in ["has_notes", "has_soundtrack"] {
        out[key] = json!(truthy(&rom[key]));
    }
    let tracks = list(&rom, "files")
        .filter(|file| or_empty(file.get("category")).to_lowercase() == "soundtrack");
    out["soundtrack_count"] = json!(tracks.count());
    out["notes_count"] = json!(list(&rom, "all_user_notes").count());
    out["ra_id"] = json!(int_of(rom.get("ra_id")));
    let achievements = list(&rom["merged_ra_metadata"], "achievements");
    out["achievement_count"] = json!(achievements.filter(|row| row.is_object()).count());

    let config = core.status.config().get();
    let name = highscores::game_name(&out, &config);
    let resources = core.native.resource_dir();
    out["highscore_supported"] =
        json!(!name.is_empty() && highscores::is_supported(&name, &config, resources.as_deref()));
    out["highscore_game"] = json!(name);
    Ok(out)
}

// -- commands --------------------------------------------------------------------

#[tauri::command]
pub async fn core_platforms(core: tauri::State<'_, Arc<CoreState>>) -> Result<Value, CommandError> {
    away(core, |core| {
        let answer = platforms_from(core, false);
        refresh_old(core);
        answer
    })
    .await
}

/// The list with the hidden platforms in it, which a locked cabinet asks the
/// operator for.
#[tauri::command]
pub async fn core_platforms_all(
    core: tauri::State<'_, Arc<CoreState>>,
) -> Result<Value, CommandError> {
    away(core, |core| platforms_from(core, true)).await
}

#[tauri::command]
pub async fn core_platform_add(
    core: tauri::State<'_, Arc<CoreState>>,
    body: Value,
) -> Result<Value, CommandError> {
    away(core, move |core| add_platform_from(core, &body)).await
}

#[tauri::command]
pub async fn core_library(core: tauri::State<'_, Arc<CoreState>>) -> Result<Value, CommandError> {
    away(core, |core| Ok(library_from(core))).await
}

#[tauri::command]
pub async fn core_library_save(
    core: tauri::State<'_, Arc<CoreState>>,
    body: Value,
) -> Result<Value, CommandError> {
    away(core, move |core| save_library_from(core, &body)).await
}

#[tauri::command]
pub async fn core_rom(
    core: tauri::State<'_, Arc<CoreState>>,
    rom: i64,
) -> Result<Value, CommandError> {
    away(core, move |core| Ok(json!({"rom": rom_from(core, rom)?}))).await
}
