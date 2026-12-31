//! A game's saves here and on RomM: the Save data tab and its actions.
//!
//! RomM pairs saves on `(rom, slot)` and, since 5.5, files them as channels
//! (one playthrough of one ROM file) that hold a current snapshot and a
//! history.  Which local file belongs to which game, and writing one safely,
//! is `domain/saves.rs`.

use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::io::Read;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex, MutexGuard, PoisonError, TryLockError};
use std::time::{Duration, Instant};

use serde_json::{json, Value};
use unicode_normalization::{char::is_combining_mark, UnicodeNormalization};

use super::accounts::own_folder;
use super::core::{
    active_client, active_server_id, emulation_core, emulation_status_from, fetch_detail_rom,
    hostname, int_of, or_empty, CommandError, CoreState,
};
use super::emulation::{apply_game_emulator, away, ARCADE_FAMILIES};
use super::installs::platform_of;
use super::shelf::{first, Query};
use crate::domain::config::{sign_in_name, truthy, ConfigStore};
use crate::domain::launching;
use crate::domain::naming::game_files;
use crate::domain::romm::{RomMClient, RomMError, RomsQuery, CLIENT_ID};
use crate::domain::saves::{
    archived_name, back_up, base_name, clean_slot, context, emulator_name, is_zip, matches_stem,
    md5_hex, restore_folder, restored_name, rom_stem, set_time, tidy_old_backups, write_atomic,
    zip_folder, Account, Claims, Context, Inventory, LocalSave, SyncRecord, MAX_UPLOAD, SLOT,
};

mod sync;
#[cfg(target_os = "android")]
pub(super) use sync::Parts;
pub(super) use sync::{read_ahead, Ahead, Synced};

const NAMES_TTL: Duration = Duration::from_secs(300);
const HISTORY_PAGE: usize = 30;
/// Files that load a game of several files, so the ones a channel keys to.
const LOADERS: [&str; 6] = [".cue", ".gdi", ".m3u", ".ccd", ".mds", ".toc"];
const NO_SYNC: &str = "This RomM server has no save-sync API.";
const NO_CHANNELS: &str = "This RomM server has no save channels.";

/// The games of one platform by plain name.
type Names = HashMap<String, BTreeSet<i64>>;
/// Kept per server and platform.
type NamesCache = HashMap<(String, i64), (Instant, Arc<Names>)>;

pub struct SaveState {
    record: SyncRecord,
    /// One change to a save at a time: two at once could each back up the
    /// other's half-written file.
    busy: Mutex<()>,
    /// How many such changes have begun: what was read before one is old.
    turns: AtomicU64,
    names: Mutex<NamesCache>,
    /// Whose each sign-in is, by address and credentials: those never change
    /// hands.
    who: Mutex<HashMap<String, Who>>,
}

/// The account a game is played as.
#[derive(Clone, Debug, PartialEq)]
pub(super) enum Who {
    Known(Account),
    /// RomM will not say, for a token that may not read its own profile.
    Hidden,
    /// RomM did not say this time.
    Unsure,
}

impl Who {
    fn account(&self) -> Option<&Account> {
        match self {
            Who::Known(account) => Some(account),
            _ => None,
        }
    }
}

impl SaveState {
    pub fn new(data_dir: &Path) -> Self {
        SaveState {
            record: SyncRecord::new(data_dir.join("save-sync.json")),
            busy: Mutex::new(()),
            turns: AtomicU64::new(0),
            names: Mutex::default(),
            who: Mutex::default(),
        }
    }

    /// Remember whose the saves already here are.
    pub(super) fn meet(&self, server: &str, me: &Account) -> Result<(), CommandError> {
        let met = self.record.meet(server, me);
        met.map_err(|error| disk_said("write the sync record", error))
    }

    pub(super) fn one_at_a_time(&self) -> MutexGuard<'_, ()> {
        let turn = self.busy.lock().unwrap_or_else(PoisonError::into_inner);
        self.turns.fetch_add(1, Ordering::SeqCst);
        turn
    }

    /// The count of changes begun, when none is under way.
    fn quiet(&self) -> Option<u64> {
        let _turn = match self.busy.try_lock() {
            Ok(turn) => turn,
            Err(TryLockError::Poisoned(turn)) => turn.into_inner(),
            Err(TryLockError::WouldBlock) => return None,
        };
        Some(self.turns.load(Ordering::SeqCst))
    }
}

// -- refusals --------------------------------------------------------------------

/// A step that could not be done, as the page's save panel reads it.
fn stopped(message: impl Into<String>, status: &str) -> CommandError {
    let mut error = CommandError::new(409, message);
    error
        .extra
        .insert("save_sync".into(), json!({"status": status}));
    error
}

pub(super) fn romm_said(error: RomMError) -> CommandError {
    let conflict = error.status == 409;
    let mut out = CommandError::from_romm(error);
    if conflict {
        out.status = 409;
    }
    out
}

fn disk_said(doing: &str, error: std::io::Error) -> CommandError {
    stopped(format!("Could not {doing}: {error}"), "error")
}

/// A 404 or 405 about the route itself, not about a device or a row.
fn no_such_route(error: &RomMError) -> bool {
    matches!(error.status, 404 | 405) && !detail_of(error).to_lowercase().contains("device")
}

fn detail_of(error: &RomMError) -> String {
    let detail = &error.detail;
    let parts = [&detail["detail"], &detail["message"], detail];
    let mut found = parts.iter().filter_map(|part| part.as_str());
    found.next().unwrap_or(&error.message).to_string()
}

fn log(line: String) {
    println!("rommarcade: save sync: {line}");
}

// -- one game ----------------------------------------------------------------------

/// EmuLibrary's saves for this platform.  Its ids carry the platform's
/// name, so it is always asked by the catalogue's own: a binding must mean
/// the same file whatever RomM calls the folder.  With `emulator` filled the
/// inventory is that emulator's folders only: the one Play is about to start,
/// not every emulator's saves for the platform.  `known` is the catalogue's
/// name when the caller has it: asking for it takes longer than the rest.
pub(super) fn inventory_of(
    core: &CoreState,
    rom: &Value,
    emulator: &str,
    known: &str,
) -> Inventory {
    #[cfg(target_os = "android")]
    if let Err(error) = crate::android::pull_dolphin_saves() {
        log(format!("Dolphin saves pull failed: {error}"));
    }
    let slugs = ["platform_fs_slug", "platform_slug"].map(|key| or_empty(rom.get(key)));
    let Some(slug) = slugs.into_iter().find(|slug| !slug.is_empty()) else {
        return Inventory::default();
    };
    let emulator = emulator.trim();
    let ask = || -> Result<Inventory, String> {
        let library = emulation_core(&core.native, core.status.config()).map_err(|e| e.error)?;
        let call = |method: &str, payload: Value| {
            library
                .call(method, &payload)
                .map_err(|error| error.message)
        };
        let platform = if known.is_empty() {
            let asked = json!({"platform": slug.to_lowercase()});
            or_empty(call("platform_mapping", asked)?.get("platform"))
        } else {
            known.to_string()
        };
        let mut payload = json!({"platform": platform, "include_locations": true});
        if !emulator.is_empty() {
            payload["emulator"] = json!(emulator);
        }
        let own = own_folder(core.status.config(), &core.play.data);
        let own = own.filter(|_| emulator == "retroarch");
        let own = own.map(|folder| launching::own_saves(&folder));
        if let Some(folder) = &own {
            payload["saves_folder"] = json!(folder);
        }
        let mut saves = call("saves", payload)?;
        if let Some(folder) = &own {
            // An EmuLibrary that does not know the question answers with the
            // first account's folder, which is not this one's to touch.
            let ours = |row: &Value| Path::new(&or_empty(row.get("path"))).starts_with(folder);
            let keep = |rows: &mut Value| {
                if let Some(rows) = rows.as_array_mut() {
                    rows.retain(ours);
                }
            };
            keep(&mut saves["saves"]);
            for group in saves["by_emulator"].as_array_mut().into_iter().flatten() {
                keep(&mut group["locations"]);
            }
        }
        let groups = saves["by_emulator"].as_array().cloned().unwrap_or_default();
        let mut locations = Vec::new();
        let mut emulator_name = String::new();
        for group in &groups {
            locations.extend(group["locations"].as_array().into_iter().flatten().cloned());
            let name = or_empty(group.get("emulator_name"));
            if !name.is_empty()
                && (emulator.is_empty() || or_empty(group.get("emulator")) == emulator)
            {
                emulator_name = name;
            }
        }
        let emulators = call("emulators", json!({"platform": platform}))?;
        let emulators = emulators["emulators"].as_array().cloned();
        let platform_emulators: HashSet<String> = emulators
            .iter()
            .flatten()
            .map(|row| {
                let lists = row["platforms"].as_array().is_some_and(|platforms| {
                    platforms.iter().any(|entry| entry == platform.as_str())
                });
                (lists, or_empty(row.get("id")))
            })
            .filter(|(lists, id)| *lists && !id.is_empty())
            .map(|(_, id)| id)
            .collect();
        let offering = emulators.filter(|rows| !rows.is_empty()).map(|rows| {
            rows.iter()
                .filter(|row| row["platforms"][0] == platform.as_str())
                .map(|row| or_empty(row.get("id")))
                .collect()
        });
        Ok(Inventory {
            artifacts: match saves["saves"].take() {
                Value::Array(rows) => rows,
                _ => Vec::new(),
            },
            locations,
            offering,
            emulator_name,
            platform_emulators,
        })
    };
    ask().unwrap_or_else(|error| {
        log(format!("EmuLibrary saves for {slug} failed: {error}"));
        Inventory::default()
    })
}

/// Everything a save or state action needs to know about its game.
pub(super) struct Game<'a> {
    core: &'a CoreState,
    pub client: RomMClient,
    server: String,
    who: Who,
    pub id: i64,
    pub rom: Value,
    pub mapping: Value,
}

/// Who the active sign-in belongs to.
fn who_is(core: &CoreState, client: &RomMClient, server: &Value) -> Who {
    let url = or_empty(server.get("url"));
    let key = md5_hex(format!("{url} {}", server["auth"]).as_bytes());
    let cache = || {
        let who = core.saves.who.lock();
        who.unwrap_or_else(PoisonError::into_inner)
    };
    if let Some(who) = cache().get(&key) {
        return who.clone();
    }
    let who = match client.me() {
        Ok(me) => Account::new(&url, &me).map_or(Who::Hidden, Who::Known),
        Err(error) if error.status == 403 => Who::Hidden,
        Err(_) => return Who::Unsure,
    };
    cache().insert(key, who.clone());
    who
}

impl<'a> Game<'a> {
    pub fn open(core: &'a CoreState, rom_id: i64) -> Result<Self, CommandError> {
        let config = core.status.config();
        let status = emulation_status_from(&core.native, config);
        if status["provider"] != "emulibrary" {
            let mut error = CommandError::new(
                409,
                "Save sync needs EmuLibrary. Turn emulator management on in Settings, Emulators.",
            );
            let code = json!("SAVE_SYNC_PROVIDER_UNAVAILABLE");
            error.extra.insert("code".into(), code);
            error
                .extra
                .insert("provider".into(), status["provider"].clone());
            return Err(error);
        }
        let client = active_client(config)?;
        let active = config.active_server().unwrap_or(Value::Null);
        let rom = fetch_detail_rom(core, &client, rom_id)?;
        let server = server_key(config);
        let who = who_is(core, &client, &active);
        if let Some(me) = who.account() {
            core.saves.meet(&server, me)?;
        }
        let keys = ["platform_fs_slug", "platform_slug", "platform_id"];
        let platform = platform_of(core, &keys.map(|key| or_empty(rom.get(key))))?;
        let mut mapping = platform.map_or(Value::Null, |mut row| row["local"].take());
        let slug = or_empty(rom.get("platform_fs_slug"));
        let slug = if slug.is_empty() {
            or_empty(rom.get("platform_slug"))
        } else {
            slug
        };
        let own = config.game_emulators().remove(&rom_id).unwrap_or_default();
        apply_game_emulator(core, &own, &slug, &mut mapping);
        if let Some(folder) = own_folder(config, &core.play.data) {
            if mapping["launcher"] == "retroarch" {
                mapping["states_root"] = json!(launching::own_states(&folder));
            }
        }
        Ok(Game {
            core,
            client,
            server,
            who,
            id: rom_id,
            rom,
            mapping,
        })
    }

    fn config(&self) -> &ConfigStore {
        self.core.status.config()
    }

    fn record(&self) -> &SyncRecord {
        &self.core.saves.record
    }

    fn slot(&self) -> String {
        self.record().slot(&self.server, self.id)
    }

    fn inventory(&self) -> Inventory {
        // Only the emulator Play starts (Play with, else the library's pick)
        // has a say in this game's saves; another emulator's folder is not
        // where this playthrough lives.
        let emulator = or_empty(self.mapping.get("launcher"));
        // An arcade family is mapped as another platform, and its saves are
        // bound under its own name.
        let slugs = ["platform_fs_slug", "platform_slug"].map(|key| or_empty(self.rom.get(key)));
        let slug = slugs.into_iter().find(|slug| !slug.is_empty());
        let slug = slug.unwrap_or_default().trim().to_lowercase();
        let known = if ARCADE_FAMILIES.iter().any(|row| row.0 == slug) {
            String::new()
        } else {
            or_empty(self.mapping.get("platform"))
        };
        inventory_of(self.core, &self.rom, &emulator, &known)
    }

    fn claims(&self, server_names: HashSet<String>) -> Claims {
        let config = self.config();
        Claims {
            bound: owned(config, "bindings", self.id),
            elsewhere: owned_elsewhere(config, self.id),
            server_names,
        }
    }

    /// This game's saves here, given what RomM calls the ones it holds.
    fn context(&self, slot: &str, rows: &[Value]) -> Result<Context, CommandError> {
        let claims = self.claims(names_of(rows, &rom_stem(&self.rom)));
        let found = context(&self.rom, &self.inventory(), slot, &claims);
        if found.reason.is_empty() {
            Ok(found)
        } else {
            Err(stopped(found.reason, "unsupported"))
        }
    }

    /// The device this machine syncs as, empty for a paired token: the server
    /// knows the device from that.  A personal token is refused without one,
    /// and gets a device of its own, kept in the config for that sign-in: RomM
    /// has no such device for the next one.
    fn device(&self) -> Result<Option<String>, CommandError> {
        let config = self.config();
        let devices = &config.get()["save_sync"]["devices"];
        let key = format!("{}:{}", self.server, sign_in_name(&self.client.auth));
        let kept = &devices[&key];
        let id = or_empty(kept.get("device_id"));
        if kept["mode"] == "token" || !id.is_empty() {
            return Ok(Some(id));
        }
        let asked = self
            .client
            .sync_negotiate(&json!({"saves": [], "rom_ids": []}));
        let record = match asked {
            Ok(_) => json!({"mode": "token", "device_id": ""}),
            Err(error) if error.status == 400 && detail_of(&error).contains("device_id") => {
                // Kept by server alone until 0.29.0, whoever it was made for.
                let before = or_empty(devices[&self.server].get("device_id"));
                let still = !before.is_empty() && self.client.device(&before).is_ok();
                let id = if still { before } else { self.register()? };
                json!({"mode": "explicit", "device_id": id})
            }
            Err(error) if no_such_route(&error) => return Ok(None),
            Err(error) => return Err(romm_said(error)),
        };
        let id = or_empty(record.get("device_id"));
        if !self.server.is_empty() {
            config
                .update(&json!({"save_sync": {"devices": {&key: record}}}))
                .map_err(CommandError::from_config)?;
        }
        Ok(Some(id))
    }

    fn register(&self) -> Result<String, CommandError> {
        let mut payload = json!({
            "name": hostname(),
            "platform": std::env::consts::OS,
            "client": CLIENT_ID,
            "client_version": env!("ROMMARCADE_VERSION"),
            "sync_mode": "api",
            "allow_existing": true,
        });
        if !self.core.device_identifier.is_empty() {
            payload["client_device_identifier"] = json!(self.core.device_identifier);
        }
        let data = self.client.register_device(&payload).map_err(romm_said)?;
        let id = [data.get("device_id"), data.get("id")].map(or_empty);
        let id = id.into_iter().find(|id| !id.is_empty()).ok_or_else(|| {
            let message = "The RomM server did not name the device it registered for save sync.";
            stopped(message, "error")
        })?;
        log(format!("registered device {id} on RomM"));
        Ok(id)
    }

    /// The device, where a server without the API ends the action.
    fn syncing_device(&self) -> Result<String, CommandError> {
        self.device()?
            .ok_or_else(|| stopped(NO_SYNC, "unsupported"))
    }

    /// The ROM file a channel keys to: the one an emulator loads.
    fn channel_file(&self) -> i64 {
        let mut files = game_files(&self.rom);
        files.retain(|file| !truthy(&file["missing_from_fs"]));
        let name = |file: &Value| or_empty(file.get("file_name")).to_lowercase();
        files.sort_by_key(name);
        let loads = |file: &&Value| LOADERS.iter().any(|end| name(file).ends_with(end));
        let chosen = files.iter().find(loads).or(files.first());
        chosen.map_or(0, |file| int_of(file.get("id")))
    }

    fn channel(&self, id: &str) -> Result<Option<Value>, RomMError> {
        let rows = self.client.channels("channel_id", id)?;
        Ok(rows.into_iter().find(|row| or_empty(row.get("id")) == id))
    }

    /// A channel of this game, for a request that names one.
    fn own_channel(&self, id: &str) -> Result<Value, CommandError> {
        let channel = self.channel(id).map_err(channel_said)?;
        let channel =
            channel.ok_or_else(|| snapshot_stopped("error", "No such save channel on RomM."))?;
        let file = int_of(channel.get("rom_file_id"));
        let ours = || {
            let files = self.rom["files"].as_array();
            files.is_some_and(|files| files.iter().any(|row| int_of(row.get("id")) == file))
        };
        if file != 0 && !ours() {
            let message = "That save channel belongs to a different game.";
            return Err(snapshot_stopped("error", message));
        }
        Ok(channel)
    }
}

/// The names a local save may carry for these server rows: the file's own,
/// RomM's archived name (the folder behind an archive's name), and the name the
/// emulator writes for it — RomM tags a server copy with a version stamp
/// (`MK-51035_vmu_save_A1 [2026-12-01_…].bin`) while the card on disk is
/// `MK-51035_vmu_save_A1.bin`.
fn names_of(rows: &[Value], stem: &str) -> HashSet<String> {
    let names = rows.iter().map(|row| or_empty(row.get("file_name")));
    names
        .flat_map(|name| {
            [
                archived_name(&name).to_string(),
                emulator_name(&name, stem, SLOT),
                name,
            ]
        })
        .filter(|name| !name.is_empty())
        .collect()
}

fn server_key(config: &ConfigStore) -> String {
    let id = active_server_id(config);
    if id.is_empty() {
        let server = config.active_server().unwrap_or(Value::Null);
        return or_empty(server.get("url"));
    }
    id
}

// -- who owns which save ---------------------------------------------------------------

fn ids(value: &Value) -> impl Iterator<Item = String> + '_ {
    let rows = value.as_array().into_iter().flatten();
    rows.map(|id| or_empty(Some(id)))
        .filter(|id| !id.is_empty())
}

/// The ids kept for one game under `bindings` or `refused`.
fn owned(config: &ConfigStore, table: &str, rom_id: i64) -> HashSet<String> {
    ids(&config.get()["save_sync"][table][rom_id.to_string()]).collect()
}

fn owned_elsewhere(config: &ConfigStore, rom_id: i64) -> HashSet<String> {
    let config = config.get();
    let Some(table) = config["save_sync"]["bindings"].as_object() else {
        return HashSet::new();
    };
    let others = table.iter().filter(|(key, _)| **key != rom_id.to_string());
    others.flat_map(|(_, value)| ids(value)).collect()
}

fn sorted(ids: impl IntoIterator<Item = String>) -> Vec<String> {
    ids.into_iter()
        .collect::<BTreeSet<_>>()
        .into_iter()
        .collect()
}

/// A name reduced to the words that identify a game: cards have their own
/// spelling ("SONIC ADVENTURE").
fn plain(name: &str) -> String {
    let text = name.nfkd().filter(|ch| !is_combining_mark(*ch));
    let text = text.collect::<String>().to_lowercase().replace('ß', "ss");
    let text = text.replace("&apos;", "'");
    let words = text.split(|ch: char| !ch.is_ascii_alphanumeric());
    words
        .filter(|word| !word.is_empty())
        .collect::<Vec<_>>()
        .join(" ")
}

/// The one game a card's own name points at.  A platform that also has a game
/// whose name goes on from it leaves it open: Sonic Adventure 2 writes
/// "SONIC ADVENTURE" on its card too.
fn named_game(title: &str, names: &Names) -> Option<i64> {
    let key = plain(title);
    let ids = names.get(&key).filter(|ids| ids.len() == 1)?;
    let id = *ids.first()?;
    let longer = format!("{key} ");
    let sequel = names
        .iter()
        .any(|(name, ids)| name.starts_with(&longer) && ids.iter().any(|other| *other != id));
    (!sequel).then_some(id)
}

impl Game<'_> {
    fn platform_names(&self, platform: i64) -> Result<Arc<Names>, RomMError> {
        let cache = || {
            let names = self.core.saves.names.lock();
            names.unwrap_or_else(PoisonError::into_inner)
        };
        let key = (self.server.clone(), platform);
        if let Some((at, names)) = cache().get(&key) {
            if at.elapsed() < NAMES_TTL {
                return Ok(names.clone());
            }
        }
        let mut names = Names::new();
        let mut query = RomsQuery::new();
        query.limit = 500;
        query.platform_ids = vec![platform];
        loop {
            // A page that is missing could hold the game that makes a name
            // ambiguous, so an error ends the whole attempt.
            let page = self.client.roms(&query)?;
            let items = page["items"].as_array().cloned().unwrap_or_default();
            for row in &items {
                let id = int_of(row.get("id"));
                for name in ["name", "fs_name_no_tags"].map(|key| plain(&or_empty(row.get(key)))) {
                    if id != 0 && !name.is_empty() {
                        names.entry(name).or_default().insert(id);
                    }
                }
            }
            query.offset += items.len() as u32;
            if items.is_empty() || i64::from(query.offset) >= int_of(page.get("total")) {
                break;
            }
        }
        let names = Arc::new(names);
        cache().insert(key, (Instant::now(), names.clone()));
        Ok(names)
    }

    /// Bind the unclaimed cards whose own game name is certain, the same click
    /// an operator would make.
    fn claim_named(&self, offered: &[Value]) -> Result<Vec<Value>, CommandError> {
        let titled: Vec<_> = offered
            .iter()
            .map(|row| (or_empty(row.get("id")), or_empty(row.get("title"))))
            .filter(|(id, title)| !id.is_empty() && !title.is_empty())
            .collect();
        let platform = int_of(self.rom.get("platform_id"));
        if titled.is_empty() || platform == 0 {
            return Ok(Vec::new());
        }
        let names = match self.platform_names(platform) {
            Ok(names) => names,
            Err(error) => {
                log(format!("the platform's games could not be read: {error}"));
                return Ok(Vec::new());
            }
        };
        let config = self.config();
        let mut wanted: BTreeMap<i64, Vec<(String, String)>> = BTreeMap::new();
        for (id, title) in titled {
            let Some(owner) = named_game(&title, &names) else {
                continue;
            };
            // Taken off that game by hand: a claim would undo it.
            if !owned(config, "refused", owner).contains(&id) {
                wanted.entry(owner).or_default().push((id, title));
            }
        }
        let mut claimed = Vec::new();
        for (owner, mut cards) in wanted {
            let mut bound = owned(config, "bindings", owner);
            cards.retain(|(id, _)| !bound.contains(id));
            if cards.is_empty() {
                continue;
            }
            cards.sort();
            bound.extend(cards.iter().map(|(id, _)| id.clone()));
            config
                .set_save_bindings(owner, &sorted(bound))
                .map_err(CommandError::from_config)?;
            log(format!("rom {owner} now owns {} more save(s)", cards.len()));
            claimed.push(json!({
                "rom_id": owner,
                "this_game": owner == self.id,
                "names": cards.iter().map(|(_, title)| title).collect::<Vec<_>>(),
            }));
        }
        Ok(claimed)
    }
}

/// `POST /api/roms/{id}/saves/bind`: which of this machine's saves are this
/// game's.  The catalogue cannot tell for a card named by a product code.
pub fn bind_from(core: &CoreState, rom_id: i64, body: &Value) -> Result<Value, CommandError> {
    let given = [&body["artifacts"], &body["artifact"]];
    let chosen = match given.into_iter().find(|given| !given.is_null()) {
        Some(one) if one.is_string() || one.is_number() => json!([one]),
        many => many.cloned().unwrap_or(Value::Null),
    };
    if !chosen.is_array() {
        let message = "Send the save ids to bind, or [] to unbind.";
        return Err(CommandError::new(400, message));
    }
    let chosen: HashSet<String> = ids(&chosen).collect();
    let game = Game::open(core, rom_id)?;
    let known: HashSet<_> = game
        .inventory()
        .artifacts
        .iter()
        .map(|row| or_empty(row.get("id")))
        .collect();
    let unknown: Vec<_> = chosen.difference(&known).take(3).cloned().collect();
    if !known.is_empty() && !unknown.is_empty() {
        let message = format!("Not a save this machine has: {}.", unknown.join(", "));
        return Err(CommandError::new(400, message));
    }
    let config = core.status.config();
    let before = owned(config, "bindings", rom_id);
    // Taking a save off a game must outlast the next claim by name.
    let mut refused = owned(config, "refused", rom_id);
    refused.extend(before.difference(&chosen).cloned());
    refused.retain(|id| !chosen.contains(id));
    config
        .set_save_bindings(rom_id, &sorted(chosen))
        .and_then(|()| config.set_save_refusals(rom_id, &sorted(refused)))
        .map_err(CommandError::from_config)?;
    panel(&game)
}

// -- the panel -----------------------------------------------------------------------------

fn public_save(row: &Value) -> Value {
    json!({
        "id": row["id"],
        "rom_id": row["rom_id"],
        "file_name": or_empty(row.get("file_name")),
        "slot": row["slot"],
        "emulator": or_empty(row.get("emulator")),
        "size": int_of(row.get("file_size_bytes")),
        "updated_at": or_empty(row.get("updated_at")),
        "created_at": or_empty(row.get("created_at")),
        "content_hash": or_empty(row.get("content_hash")),
        "favorite": truthy(&row["is_favorite"]),
        "labels": labels(row),
        "public": truthy(&row["is_public"]),
        "missing": truthy(&row["missing_from_fs"]),
    })
}

pub(super) fn labels(row: &Value) -> Value {
    let labels = row.get("labels").filter(|labels| truthy(labels));
    labels.cloned().unwrap_or(json!([]))
}

fn public_snapshot(row: &Value) -> Value {
    let (save, device) = (&row["save"], &row["device"]);
    let slots = row["states"].as_object().into_iter().flatten();
    let slots = slots.filter_map(|(_, slots)| slots.as_object().map(|slots| slots.len()));
    let device_name = [device.get("name"), device.get("client")].map(or_empty);
    json!({
        "id": int_of(row.get("id")),
        "kind": or_empty(row.get("kind")),
        "channel_id": or_empty(row.get("channel_id")),
        "parent_snapshot_id": row["parent_snapshot_id"],
        "created_at": or_empty(row.get("created_at")),
        "emulator": or_empty(row.get("emulator")),
        "device": device_name.into_iter().find(|name| !name.is_empty()).unwrap_or_default(),
        "is_own_device": truthy(&device["is_own"]),
        "is_hardcore": truthy(&row["is_hardcore"]),
        "is_pinned": truthy(&row["is_pinned"]),
        "pin_count": int_of(row.get("pin_count")),
        "is_public": truthy(&row["is_public"]),
        "save_id": int_of(save.get("id")),
        "file_name": or_empty(save.get("file_name")),
        "size": int_of(save.get("file_size_bytes")),
        "content_hash": or_empty(save.get("content_hash")),
        "save_emulator": or_empty(save.get("emulator")),
        "save_core": or_empty(save.get("core")),
        "state_slots": slots.sum::<usize>(),
        "thumbnail": truthy(&row["thumbnail"]),
    })
}

fn public_channel(row: &Value) -> Value {
    let label = or_empty(row.get("label"));
    let current = row.get("current").filter(|current| truthy(current));
    json!({
        "id": or_empty(row.get("id")),
        "label": if label.is_empty() { "default" } else { &label },
        "is_own": truthy(&row["is_own"]),
        "owner": or_empty(row.get("owner_username")),
        "is_public": truthy(&row["is_public"]),
        "is_hardcore": truthy(&row["is_hardcore"]),
        "current_snapshot_id": row["current_snapshot_id"],
        "snapshot_count": int_of(row.get("snapshot_count")),
        "rom_file_id": row["rom_file_id"],
        "created_at": or_empty(row.get("created_at")),
        "updated_at": or_empty(row.get("updated_at")),
        "current": current.map(public_snapshot),
    })
}

/// The server's own snapshot retention and branch lifetime, when it says.
fn limits(client: &RomMClient) -> Value {
    let heartbeat = client.heartbeat().unwrap_or(Value::Null);
    let mut out = json!({});
    for (key, name) in [
        ("SNAPSHOT_RETENTION", "retention"),
        ("SNAPSHOT_BRANCH_LIFETIME_DAYS", "branch_days"),
    ] {
        let value = heartbeat["SAVE_SYNC"][key].as_i64();
        if let Some(value) = value.filter(|value| *value > 0) {
            out[name] = json!(value);
        }
    }
    out
}

fn updated(row: &Value) -> String {
    or_empty(row.get("updated_at"))
}

/// The newest save in one slot.
fn head_of<'a>(rows: &'a [Value], slot: &str) -> Option<&'a Value> {
    newest(rows.iter().filter(|row| or_empty(row.get("slot")) == slot))
}

/// The first of the rows with the latest time.
fn newest<'a>(rows: impl Iterator<Item = &'a Value>) -> Option<&'a Value> {
    rows.reduce(|best, row| {
        if updated(row) > updated(best) {
            row
        } else {
            best
        }
    })
}

impl Game<'_> {
    fn channels(&self) -> Result<Value, CommandError> {
        let file = self.channel_file();
        if file == 0 {
            return Ok(json!({"channels": [], "channels_supported": true, "rom_file_id": 0}));
        }
        match self.client.channels("rom_file_id", &file.to_string()) {
            Ok(rows) => Ok(json!({
                "channels": rows.iter().map(public_channel).collect::<Vec<_>>(),
                "channels_supported": true,
                "rom_file_id": file,
            })),
            Err(error) if no_such_route(&error) => {
                Ok(json!({"channels": [], "channels_supported": false}))
            }
            Err(error) => Err(romm_said(error)),
        }
    }
}

fn panel(game: &Game) -> Result<Value, CommandError> {
    let slot = game.slot();
    let config = game.config();
    let device = game.device()?;
    let mut supported = device.is_some();
    // What RomM calls this game's saves says which local file is this game's,
    // so it is read before the local side.
    let mut rows = Vec::new();
    if supported {
        match game.client.saves(game.id) {
            Ok(found) => rows = found,
            Err(error) if no_such_route(&error) => supported = false,
            Err(error) => return Err(romm_said(error)),
        }
    }
    let names = names_of(&rows, &rom_stem(&game.rom));
    let inventory = game.inventory();
    let find = || context(&game.rom, &inventory, &slot, &game.claims(names.clone()));
    let mut here = find();
    let claimed = game.claim_named(&here.bindable)?;
    if !claimed.is_empty() {
        here = find();
    }
    let bound = owned(config, "bindings", game.id);
    let binding = inventory
        .artifacts
        .iter()
        .map(|row| or_empty(row.get("id")));
    let binding: Vec<_> = binding.filter(|id| bound.contains(id)).collect();
    let settings = &config.get()["save_sync"];
    let on = |key: &str| settings.get(key).is_none_or(truthy);
    let conflicts = or_empty(settings.get("conflicts")).to_lowercase();
    let launcher = ["launcher_name", "launcher"].map(|key| or_empty(game.mapping.get(key)));
    let main = here.saves.first();
    let mut out = json!({
        "rom_id": game.id,
        "slot": slot,
        "provider": "emulibrary",
        "binding": binding,
        "bindable": here.bindable,
        "supported": supported && here.reason.is_empty() && !here.root.is_empty(),
        "sync": {
            "enabled": on("enabled"),
            "play_gate": on("play_gate"),
            "conflicts": if conflicts.is_empty() { "block" } else { &conflicts },
        },
        "server": [],
        "slots": [],
        "local": [],
        "playing": main.map_or("", |save| &save.name),
        "playing_at": main.map_or("", |save| &save.modified),
        "root": here.root,
        "emulator": launcher.into_iter().find(|name| !name.is_empty()).unwrap_or_default(),
        "core": or_empty(game.mapping.get("core")),
        "title_id": here.title_id,
        "claimed": claimed,
    });
    if let Some(device) = &device {
        out["device"] = json!(if device.is_empty() { "token" } else { device });
    }
    let local = here.saves.iter().enumerate().map(|(at, save)| {
        json!({
            "name": save.name,
            "slot": save.slot,
            "size": save.size,
            "mtime": save.modified,
            "hash": save.hash,
            "dir": save.is_dir,
            "main": at == 0,
            "path": save.path,
            "title": save.title,
        })
    });
    out["local"] = local.collect();
    if !supported {
        out["reason"] = json!(NO_SYNC);
        return Ok(out);
    }
    rows.sort_by_key(|row| std::cmp::Reverse(updated(row)));
    let hash = main.map_or("", |save| save.hash.as_str());
    let (mut server, mut synced) = (Vec::new(), false);
    let mut slots: BTreeMap<(bool, String), Value> = BTreeMap::new();
    for row in &rows {
        let name = or_empty(row.get("slot"));
        let entry = slots
            .entry((name.is_empty(), name.clone()))
            .or_insert_with(|| json!({"slot": row["slot"], "count": 0, "latest": row["id"]}));
        entry["count"] = json!(int_of(entry.get("count")) + 1);
        let mut item = public_save(row);
        let current = !name.is_empty() && entry["latest"] == row["id"];
        let same = !hash.is_empty() && row["content_hash"] == hash;
        item["current"] = json!(current);
        item["matches_local"] = json!(same);
        // A channel's current save has no slot of its own; the same bytes in
        // it mean both sides agree.
        synced |= same && (name.is_empty() || (name == slot && current));
        server.push(item);
    }
    out["server"] = json!(server);
    out["synced"] = json!(synced);
    out["slots"] = slots.into_values().collect();
    if let (Some(out), Value::Object(channels)) = (out.as_object_mut(), game.channels()?) {
        out.extend(channels);
    }
    out["limits"] = limits(&game.client);
    // A local folder this app cannot read does not hide the saves RomM holds:
    // they can still be listed, downloaded and managed.
    if !here.reason.is_empty() {
        out["reason"] = json!(here.reason);
    }
    Ok(out)
}

/// `GET /api/roms/{id}/saves`.
pub fn saves_from(core: &CoreState, rom_id: i64) -> Result<Value, CommandError> {
    panel(&Game::open(core, rom_id)?)
}

// -- channels and their history ------------------------------------------------------------

fn snapshot_stopped(status: &str, message: &str) -> CommandError {
    let mut error = CommandError::new(if status == "branch" { 409 } else { 502 }, message);
    let code = format!("SAVE_SNAPSHOT_{}", status.to_uppercase());
    error.extra.insert("code".into(), json!(code));
    error.extra.insert("snapshot_status".into(), json!(status));
    error
}

fn channel_said(error: RomMError) -> CommandError {
    if no_such_route(&error) {
        snapshot_stopped("unsupported", NO_CHANNELS)
    } else {
        romm_said(error)
    }
}

/// `GET /api/roms/{id}/saves/channels`: every channel, or one's history.
pub fn channels_from(
    core: &CoreState,
    rom_id: i64,
    channel: &str,
    cursor: &str,
) -> Result<Value, CommandError> {
    let game = Game::open(core, rom_id)?;
    let mut out = if channel.is_empty() {
        game.channels()?
    } else {
        let row = game.own_channel(channel)?;
        let page = game.client.snapshots(channel, HISTORY_PAGE, cursor);
        let page = page.map_err(romm_said)?;
        let more = page.len() >= HISTORY_PAGE;
        json!({
            "channel": public_channel(&row),
            "snapshots": page.iter().map(public_snapshot).collect::<Vec<_>>(),
            "cursor": page.last().filter(|_| more).map(|row| &row["id"]),
            "more": more,
        })
    };
    out["limits"] = limits(&game.client);
    Ok(out)
}

/// `POST /api/roms/{id}/saves/snapshots`: make an older snapshot the channel's
/// current one, start a channel from it, or keep it past the retention limit.
pub fn snapshot_from(core: &CoreState, rom_id: i64, body: &Value) -> Result<Value, CommandError> {
    let refuse = |message: &str| Err(snapshot_stopped("error", message));
    let op = or_empty(body.get("op")).trim().to_lowercase();
    let channel_id = or_empty(body.get("channel_id")).trim().to_string();
    let snapshot_id = int_of(body.get("snapshot_id"));
    if !matches!(op.as_str(), "restore" | "fork" | "pin" | "unpin") {
        return refuse("Unknown save channel action.");
    }
    if channel_id.is_empty() {
        return refuse("A save channel is required.");
    }
    if snapshot_id <= 0 {
        return refuse("A snapshot is required.");
    }
    let game = Game::open(core, rom_id)?;
    let channel = game.own_channel(&channel_id)?;
    if op.ends_with("pin") {
        let row = game.client.pin_snapshot(snapshot_id, op == "pin");
        let row = row.map_err(romm_said)?;
        let row = Some(&row).filter(|row| truthy(row)).map(public_snapshot);
        return Ok(json!({"channel": public_channel(&channel), "snapshot": row}));
    }
    let snapshot = game.client.snapshot(snapshot_id).map_err(romm_said)?;
    if int_of(snapshot.get("id")) != snapshot_id {
        return refuse("That snapshot is not on RomM any more.");
    }
    let file = match int_of(channel.get("rom_file_id")) {
        0 => game.channel_file(),
        file => file,
    };
    if file == 0 {
        return refuse("This game has no file a channel can hold.");
    }
    let device = game.syncing_device()?;
    let mut manifest = json!({"rom_file_id": file, "parent_snapshot_id": snapshot_id});
    if truthy(&snapshot["is_hardcore"]) {
        manifest["is_hardcore"] = json!(true);
    }
    if op == "restore" {
        manifest["channel_id"] = json!(channel_id);
        manifest["expected_current_id"] = channel["current_snapshot_id"].clone();
    } else {
        let label = or_empty(body.get("label")).trim().to_string();
        let from = or_empty(public_channel(&channel).get("label"));
        let label = if label.is_empty() {
            clean_slot(&format!("{from} fork"))
        } else {
            label
        };
        manifest["label"] = json!(label);
        manifest["expected_current_id"] = Value::Null;
    }
    let pushed = game.client.push_snapshot(&manifest, &device);
    let result = pushed.map_err(|error| match error.status {
        409 => snapshot_stopped(
            "branch",
            "Another device pushed to this channel first. Refresh and try again — \
             the earlier push is kept as a branch.",
        ),
        _ => channel_said(error),
    })?;
    let moved = match or_empty(result.get("channel_id")) {
        id if id.is_empty() => channel_id,
        id => id,
    };
    // It is done; a failure to read it back must not say otherwise.
    let refreshed = game.channel(&moved).ok().flatten().unwrap_or(channel);
    Ok(json!({
        "ok": true,
        "op": op,
        "snapshot": public_snapshot(&result),
        "channel": public_channel(&refreshed),
    }))
}

// -- uploading ---------------------------------------------------------------------------------

/// Whether an upload may take the place of a version the server has.
#[derive(Clone, Copy, PartialEq)]
enum Over {
    Never,
    /// Only when the slot moved on: the user chose this save, or just played it.
    IfMoved,
    Always,
}

impl Game<'_> {
    /// Store a save in its slot.  The server refuses when the slot moved on
    /// since this machine last synced, and keeps both versions when told to go on.
    fn push(
        &self,
        save: &mut LocalSave,
        device: &str,
        over: Over,
    ) -> Result<(Value, usize), CommandError> {
        let too_large = || stopped("That save is larger than the server allows.", "error");
        let read = |error| disk_said("read that save", error);
        let (data, name) = if save.is_dir {
            let data = zip_folder(&save.path).map_err(read)?;
            (data, format!("{}.zip", save.name))
        } else {
            if save.path.metadata().map_err(read)?.len() > MAX_UPLOAD {
                return Err(too_large());
            }
            let data = std::fs::read(&save.path).map_err(read)?;
            // The hash of what is sent, whatever the emulator wrote meanwhile.
            save.hash = md5_hex(&data);
            (data, save.name.clone())
        };
        if data.len() as u64 > MAX_UPLOAD {
            return Err(too_large());
        }
        let emulator = ["core", "launcher"].map(|key| or_empty(self.mapping.get(key)));
        let emulator = emulator.into_iter().find(|name| !name.is_empty());
        let send = |overwrite: &str| {
            let params = [
                ("rom_id", self.id.to_string()),
                ("emulator", emulator.clone().unwrap_or_default()),
                ("slot", save.slot.clone()),
                ("device_id", device.to_string()),
                ("content_hash", save.hash.clone()),
                ("overwrite", overwrite.to_string()),
            ];
            self.client.upload_asset("save", &params, &name, &data)
        };
        let stored = match send(if over == Over::Always { "true" } else { "" }) {
            Err(error) if error.status == 409 && over == Over::IfMoved => send("true"),
            other => other,
        };
        let stored = stored.map_err(romm_said)?;
        let hash = or_empty(stored.get("content_hash"));
        let hash = if hash.is_empty() { &save.hash } else { &hash };
        self.agree(save, hash, &stored["id"])?;
        self.log(format!(
            "uploaded {name} ({}) for rom {}",
            save.slot, self.id
        ));
        self.file_as_snapshot(&stored, device, "");
        Ok((stored["id"].clone(), data.len()))
    }

    fn agree(&self, save: &LocalSave, hash: &str, id: &Value) -> Result<(), CommandError> {
        self.record()
            .agree(&self.server, self.id, save, hash, id, self.who.account())
            .map_err(|error| disk_said("write the sync record", error))
    }

    fn keep_slot(&self, slot: &str) -> Result<(), CommandError> {
        self.record()
            .set_slot(&self.server, self.id, slot)
            .map_err(|error| disk_said("write the sync record", error))
    }

    /// A save sent through the slot API can stay a legacy row RomM calls
    /// "Older client".  Naming it makes it its channel's first snapshot; the
    /// server copies the bytes it has.  The save is stored either way, so
    /// nothing here fails the upload.
    /// `filed` names a channel already seen to have one.
    fn file_as_snapshot(&self, row: &Value, device: &str, filed: &str) {
        let (save_id, channel_id) = (int_of(row.get("id")), or_empty(row.get("channel_id")));
        if save_id == 0 || channel_id.is_empty() || channel_id == filed {
            return;
        }
        let stays = |why: &str| log(format!("save {save_id} stays a legacy row: {why}"));
        let channel = match self.channel(&channel_id) {
            Ok(Some(channel)) => channel,
            Ok(None) => return,
            Err(error) => return stays(&error.message),
        };
        if truthy(&channel["current"]) {
            // It is the snapshot already, or the server kept another on
            // purpose; pushing would make a branch.
            return;
        }
        let file = self.channel_file();
        if file == 0 {
            return stays("the game has no file for a channel");
        }
        let mut manifest = json!({
            "rom_file_id": file,
            "save": {"copy_of": save_id},
            "channel_id": channel_id,
        });
        let [core, launcher] = ["core", "launcher"].map(|key| or_empty(self.mapping.get(key)));
        let emulator = if launcher.is_empty() {
            &core
        } else {
            &launcher
        };
        for (key, value) in [("emulator", emulator), ("core", &core)] {
            if !value.is_empty() {
                manifest[key] = json!(value);
            }
        }
        if let Err(error) = self.client.push_snapshot(&manifest, device) {
            stays(&error.message);
        }
    }
}

/// `POST /api/roms/{id}/saves/upload`: one of this machine's saves as the
/// game's synced one.
pub fn upload_from(core: &CoreState, rom_id: i64, name: &str) -> Result<Value, CommandError> {
    let game = Game::open(core, rom_id)?;
    let _turn = core.saves.one_at_a_time();
    let slot = game.slot();
    let rows = game.client.saves(rom_id).map_err(romm_said)?;
    let mut here = game.context(&slot, &rows)?;
    let name = base_name(name);
    if name.is_empty() || here.root.is_empty() {
        let message = "That save is not in this game's save folder.";
        return Err(stopped(message, "error"));
    }
    let known = here.saves.iter().position(|save| save.name == name);
    let mut save = match known {
        Some(at) => here.saves.swap_remove(at),
        None => {
            let path = Path::new(&here.root).join(name);
            if !path.exists() {
                let message = "That save file is no longer on this machine.";
                return Err(stopped(message, "error"));
            }
            if !matches_stem(name, &here.stem) {
                return Err(stopped("That file does not belong to this game.", "error"));
            }
            LocalSave::read(&path, &slot)
        }
    };
    let device = game.syncing_device()?;
    // A channel's current save has no slot of its own, so it stands in for a
    // slot that holds nothing.
    let head = head_of(&rows, &save.slot)
        .or_else(|| head_of(&rows, ""))
        .or_else(|| newest(rows.iter()));
    let held =
        head.filter(|row| !save.hash.is_empty() && row["content_hash"] == save.hash.as_str());
    if let Some(row) = held {
        game.agree(&save, &save.hash, &row["id"])?;
        game.file_as_snapshot(row, &device, "");
        return Ok(json!({
            "slot": save.slot,
            "file": save.name,
            "save_id": row["id"],
            "bytes": 0,
            "no_op": true,
        }));
    }
    let (id, bytes) = game.push(&mut save, &device, Over::IfMoved)?;
    game.keep_slot(&save.slot)?;
    Ok(json!({"slot": save.slot, "file": save.name, "save_id": id, "bytes": bytes}))
}

fn wanted_slot(slot: &str) -> Result<String, CommandError> {
    let slot = clean_slot(slot);
    if slot.is_empty() {
        let message = "A slot name needs letters, digits, dots, dashes or underscores.";
        return Err(CommandError::new(400, message));
    }
    Ok(slot)
}

/// `POST /api/roms/{id}/saves/slot`: the slot this game syncs here.
pub fn set_slot_from(core: &CoreState, rom_id: i64, slot: &str) -> Result<Value, CommandError> {
    let slot = wanted_slot(slot)?;
    let game = Game::open(core, rom_id)?;
    game.keep_slot(&slot)?;
    panel(&game)
}

/// `POST /api/roms/{id}/saves/slots`.  RomM has no empty slot: this machine's
/// save is the first version, or the next play writes one.
pub fn create_slot_from(
    core: &CoreState,
    rom_id: i64,
    slot: &str,
    seed: bool,
) -> Result<Value, CommandError> {
    let slot = wanted_slot(slot)?;
    let game = Game::open(core, rom_id)?;
    let turn = core.saves.one_at_a_time();
    let rows = game.client.saves(rom_id).map_err(romm_said)?;
    let here = game.context(&slot, &rows)?;
    let mut created = json!({"slot": slot, "seeded": false, "file": ""});
    if let Some(mut save) = here.saves.into_iter().next().filter(|_| seed) {
        let (id, _) = game.push(&mut save, &game.syncing_device()?, Over::IfMoved)?;
        created = json!({"slot": slot, "seeded": true, "file": save.name, "save_id": id});
    }
    game.keep_slot(&slot)?;
    drop(turn);
    let mut out = panel(&game)?;
    out["created"] = created;
    Ok(out)
}

// -- downloading -------------------------------------------------------------------------------

fn header(response: &reqwest::blocking::Response, name: &str) -> String {
    let value = response.headers().get(name);
    let value = value.map(|value| String::from_utf8_lossy(value.as_bytes()).into_owned());
    value.unwrap_or_default()
}

/// The whole answer, or a refusal when it is larger than any save.
pub(super) fn read_all(
    response: reqwest::blocking::Response,
    too_large: &str,
) -> Result<Vec<u8>, CommandError> {
    let expected = response.content_length();
    let mut data = Vec::new();
    response
        .take(MAX_UPLOAD + 1)
        .read_to_end(&mut data)
        .map_err(|error| CommandError::new(502, format!("RomM stopped answering: {error}")))?;
    if data.len() as u64 > MAX_UPLOAD {
        return Err(stopped(too_large, "error"));
    }
    if expected.is_some_and(|expected| expected != data.len() as u64) {
        return Err(CommandError::new(502, "RomM stopped answering part way."));
    }
    Ok(data)
}

/// A server save that is in place here.
struct Brought {
    save: LocalSave,
    /// The save it replaced.
    backup: Option<PathBuf>,
    bytes: usize,
}

impl Game<'_> {
    /// Write one server save where the emulator looks for it: over `held`, the
    /// save of that slot here, or under the name the emulator uses.
    fn bring(
        &self,
        here: &Context,
        wanted: &Value,
        slot: &str,
        held: Option<&LocalSave>,
        device: &str,
    ) -> Result<Brought, CommandError> {
        let save_id = int_of(wanted.get("id"));
        let root = PathBuf::from(&here.root);
        let place = |name: &str, is_dir: bool| {
            let held = held.filter(|save| save.is_dir == is_dir);
            let held = held.or_else(|| here.saves.iter().find(|save| save.name == name));
            held.map_or_else(|| root.join(name), |save| save.path.clone())
        };
        let response = self.client.open_save(save_id, device, "");
        let response = response.map_err(romm_said)?;
        let kind = header(&response, "content-type");
        let content = read_all(
            response,
            "That save is larger than RomMArcade will restore.",
        )?;
        if content.is_empty() {
            return Err(stopped("RomM returned an empty save.", "error"));
        }
        if kind.contains("text/html") {
            let message = "RomM returned a web page instead of the save.";
            return Err(stopped(message, "error"));
        }
        std::fs::create_dir_all(&root).map_err(|error| disk_said("make the save folder", error))?;
        tidy_old_backups(&root);
        let name = or_empty(wanted.get("file_name"));
        let mut backup = None;
        let target = if is_zip(&content, &kind) {
            let folder = archived_name(&name);
            let folder = if folder.is_empty() {
                &here.stem
            } else {
                folder
            };
            let target = place(folder, true);
            backup = restore_folder(&content, &target).map_err(|error| {
                stopped(format!("Could not restore that save: {error}"), "error")
            })?;
            target
        } else {
            let target = place(&restored_name(&name, &here.stem, slot), false);
            if target.exists() {
                let copied = back_up(&target);
                backup = Some(copied.map_err(|error| disk_said("back up the save here", error))?);
            }
            write_atomic(&target, &content).map_err(|error| disk_said("write the save", error))?;
            set_time(&target, &updated(wanted));
            target
        };
        log(format!(
            "wrote save {save_id} ({slot}) to {}",
            target.display()
        ));
        Ok(Brought {
            save: LocalSave::read(&target, slot),
            backup,
            bytes: content.len(),
        })
    }

    /// Tell RomM this device has that save now.
    fn confirm(&self, row: &Value, device: &str) {
        let (id, hash) = (int_of(row.get("id")), or_empty(row.get("content_hash")));
        if device.is_empty() {
            return;
        }
        if let Err(error) = self.client.confirm_save(id, device, &hash) {
            log(format!("RomM did not confirm save {id}: {}", error.message));
        }
    }
}

/// `POST /api/roms/{id}/saves/restore`: write one server save here and make it
/// the game's synced save.
pub fn restore_from(core: &CoreState, rom_id: i64, save_id: i64) -> Result<Value, CommandError> {
    if save_id <= 0 {
        return Err(CommandError::new(400, "A save_id is required."));
    }
    let game = Game::open(core, rom_id)?;
    let _turn = core.saves.one_at_a_time();
    let slot = game.slot();
    let wanted = game.client.save(save_id).map_err(romm_said)?;
    if int_of(wanted.get("rom_id")) != rom_id {
        return Err(stopped("That save belongs to a different game.", "error"));
    }
    let here = game.context(&slot, std::slice::from_ref(&wanted))?;
    if here.root.is_empty() || here.stem.is_empty() {
        let message = "No save folder is known for this platform.";
        return Err(stopped(message, "error"));
    }
    let device = game.syncing_device()?;
    let got = game.bring(&here, &wanted, &slot, None, &device)?;
    let mut save = got.save;
    // The chosen version becomes the slot's newest, so the next launch here or
    // elsewhere starts from it.  When it already is, a copy would only add a
    // duplicate.
    let rows = game.client.saves(rom_id).unwrap_or_default();
    let head = head_of(&rows, &slot);
    let held =
        head.is_some_and(|row| !save.hash.is_empty() && row["content_hash"] == save.hash.as_str());
    let uploaded = if held {
        game.agree(&save, &save.hash, &json!(save_id))?;
        json!(save_id)
    } else {
        game.push(&mut save, &device, Over::IfMoved)?.0
    };
    game.keep_slot(&slot)?;
    game.confirm(&wanted, &device);
    Ok(json!({
        "save_id": save_id,
        "slot": slot,
        "path": save.path,
        "bytes": got.bytes,
        "backup": got.backup.unwrap_or_default(),
        "uploaded": uploaded,
        "promoted": !held,
        "file": save.name,
    }))
}

/// The file name a download answer carries.
fn offered_name(disposition: &str, save_path: &str) -> String {
    let decode = |text: &str| crate::front::percent_decode(text, false);
    let at = base_name(decode(save_path).trim_end_matches(['/', '\\'])).to_string();
    if !at.is_empty() {
        return at;
    }
    let lowered = disposition.to_lowercase();
    let value = |marker: &str| {
        let from = lowered.find(marker)? + marker.len();
        let text = disposition.get(from..)?.split(';').next()?;
        Some(text.trim().trim_matches('"').to_string())
    };
    let name = value("filename*=utf-8''").map(|name| decode(&name));
    let name = name.or_else(|| value("filename=")).unwrap_or_default();
    base_name(&name).to_string()
}

pub struct Download {
    pub data: Vec<u8>,
    pub content_type: String,
    pub name: String,
    pub converted: bool,
}

/// `GET /api/saves/{id}/download`, converted for `core` when the server can:
/// a save it cannot convert is still the save.
pub fn download(core: &CoreState, save_id: i64, for_core: &str) -> Result<Download, CommandError> {
    let client = active_client(core.status.config())?;
    let mut converted = !for_core.is_empty();
    let response = match client.open_save(save_id, "", for_core) {
        Err(error) if converted && matches!(error.status, 400 | 404 | 409 | 422 | 501 | 503) => {
            log(format!(
                "RomM could not convert save {save_id} for {for_core}: {}",
                error.message
            ));
            converted = false;
            client.open_save(save_id, "", "")
        }
        other => other,
    };
    let response = response.map_err(romm_said)?;
    let name = offered_name(
        &header(&response, "content-disposition"),
        &header(&response, "x-save-path"),
    );
    let content_type = header(&response, "content-type");
    let data = read_all(
        response,
        "That save is larger than RomMArcade will download.",
    )?;
    Ok(Download {
        data,
        content_type,
        name: if name.is_empty() {
            format!("save-{save_id}.bin")
        } else {
            name
        },
        converted,
    })
}

// -- changing what RomM holds ---------------------------------------------------------------------

/// `POST /api/saves/delete` and `/api/states/delete`.  Local files stay.
pub fn delete_from(core: &CoreState, kind: &str, body: &Value) -> Result<Value, CommandError> {
    let rows = [&body[kind], &body["ids"]]
        .into_iter()
        .find(|rows| !rows.is_null());
    let rows = rows
        .and_then(Value::as_array)
        .ok_or_else(|| CommandError::new(400, "A list of IDs is required."))?;
    let mut ids = Vec::new();
    for row in rows {
        let id = row.as_i64().or_else(|| row.as_str()?.trim().parse().ok());
        let id = id.ok_or_else(|| CommandError::new(400, "Every ID must be a number."))?;
        if id > 0 && !ids.contains(&id) {
            ids.push(id);
        }
    }
    if ids.is_empty() {
        return Err(CommandError::new(
            400,
            "Choose at least one item to delete.",
        ));
    }
    let client = active_client(core.status.config())?;
    client.delete_assets(kind, &ids).map_err(romm_said)?;
    Ok(json!({"deleted": ids, "kind": kind}))
}

/// `POST /api/saves/{id}/{action}`.
pub fn change_from(
    core: &CoreState,
    save_id: i64,
    action: &str,
    body: &Value,
) -> Result<Value, CommandError> {
    let client = active_client(core.status.config())?;
    let (what, change) = match action {
        "favorite" => (action, json!({"is_favorite": truthy(&body["is_favorite"])})),
        "visibility" => (action, json!({"is_public": truthy(&body["is_public"])})),
        "labels" => {
            let labels = ids(&body["labels"]).filter(|label| !label.trim().is_empty());
            (action, json!({"labels": labels.collect::<Vec<_>>()}))
        }
        "rename" => {
            let name = or_empty(body.get("file_name")).trim().to_string();
            if name.is_empty() {
                return Err(CommandError::new(400, "A file name is required."));
            }
            ("file-name", json!({"file_name": name}))
        }
        "delete" => {
            client
                .delete_assets("saves", &[save_id])
                .map_err(romm_said)?;
            return Ok(json!({"deleted": true, "id": save_id}));
        }
        _ => return Err(CommandError::new(404, "Unknown save action.")),
    };
    let save = client.change_save(save_id, what, &change);
    Ok(json!({"save": save.map_err(romm_said)?}))
}

// -- commands ------------------------------------------------------------------------------------------

type Core<'a> = tauri::State<'a, Arc<CoreState>>;
type Answer = Result<Value, CommandError>;

#[tauri::command]
pub async fn core_rom_saves(core: Core<'_>, rom: i64) -> Answer {
    away(core, move |core| saves_from(core, rom)).await
}

/// Whether Dolphin's folder is connected on Android and where its saves are
/// mirrored for EmuLibrary to scan.
#[tauri::command]
pub fn core_dolphin_status() -> Value {
    #[cfg(target_os = "android")]
    {
        crate::android::dolphin_status()
    }
    #[cfg(not(target_os = "android"))]
    {
        json!({"supported": false, "connected": false})
    }
}

/// Opens Android's folder picker for Dolphin's DocumentsProvider.  The picker
/// answers after the player chooses the root, and the first pull runs then.
#[tauri::command]
pub async fn core_dolphin_connect() -> Answer {
    #[cfg(target_os = "android")]
    {
        tauri::async_runtime::spawn_blocking(crate::android::connect_dolphin)
            .await
            .map_err(|error| {
                CommandError::new(500, format!("The Dolphin folder picker stopped: {error}"))
            })?
            .map_err(|error| CommandError::new(409, error))
    }
    #[cfg(not(target_os = "android"))]
    {
        Err(CommandError::new(
            400,
            "Dolphin's save folder can only be connected in the Android app.",
        ))
    }
}

/// The Android app is back in the foreground after an emulator was started:
/// the emulator has closed, so read its save and upload it if it changed.
#[tauri::command]
pub async fn core_play_returned(core: Core<'_>) -> Answer {
    away(core, move |core| Ok(super::play::finish_pending(core))).await
}

#[tauri::command]
pub async fn core_save_channels(core: Core<'_>, rom: i64, query: Query) -> Answer {
    away(core, move |core| {
        let [channel, cursor] = ["channel", "cursor"].map(|key| first(&query, key).trim());
        channels_from(core, rom, channel, cursor)
    })
    .await
}

#[tauri::command]
pub async fn core_save_bind(core: Core<'_>, rom: i64, body: Value) -> Answer {
    away(core, move |core| bind_from(core, rom, &body)).await
}

#[tauri::command]
pub async fn core_save_snapshot(core: Core<'_>, rom: i64, body: Value) -> Answer {
    away(core, move |core| snapshot_from(core, rom, &body)).await
}

#[tauri::command]
pub async fn core_save_restore(core: Core<'_>, rom: i64, body: Value) -> Answer {
    away(core, move |core| {
        restore_from(core, rom, int_of(body.get("save_id")))
    })
    .await
}

#[tauri::command]
pub async fn core_save_upload(core: Core<'_>, rom: i64, body: Value) -> Answer {
    away(core, move |core| {
        upload_from(core, rom, &or_empty(body.get("name")))
    })
    .await
}

#[tauri::command]
pub async fn core_save_slot(core: Core<'_>, rom: i64, body: Value) -> Answer {
    away(core, move |core| {
        set_slot_from(core, rom, &or_empty(body.get("slot")))
    })
    .await
}

#[tauri::command]
pub async fn core_save_slot_create(core: Core<'_>, rom: i64, body: Value) -> Answer {
    away(core, move |core| {
        let seed = body.get("seed").is_none_or(truthy);
        create_slot_from(core, rom, &or_empty(body.get("slot")), seed)
    })
    .await
}

#[tauri::command]
pub async fn core_save_change(core: Core<'_>, save: i64, action: String, body: Value) -> Answer {
    away(core, move |core| change_from(core, save, &action, &body)).await
}

#[tauri::command]
pub async fn core_assets_delete(core: Core<'_>, kind: String, body: Value) -> Answer {
    away(core, move |core| {
        if !matches!(kind.as_str(), "saves" | "states") {
            return Err(CommandError::new(404, "Unknown kind of file."));
        }
        delete_from(core, &kind, &body)
    })
    .await
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_tagged_server_card_names_the_local_file() {
        let rows = vec![
            json!({"file_name": "MK-51035_vmu_save_A1 [2026-12-01_13-07-19-025].bin", "slot": null}),
            json!({"file_name": "Zelda [2026-11-26_12-00].srm", "slot": "autosave"}),
        ];
        let names = names_of(&rows, "Zelda");
        // The card's own name, without RomM's version tag, is what is on disk.
        assert!(names.contains("MK-51035_vmu_save_A1.bin"));
        assert!(names.contains("Zelda.srm"));
    }

    #[test]
    fn a_card_is_claimed_only_when_one_game_can_own_its_name() {
        let names = |games: &[(i64, &str)]| {
            let mut names = Names::new();
            for (id, name) in games {
                names.entry(plain(name)).or_default().insert(*id);
            }
            names
        };
        let one = names(&[(1, "Sonic Adventure"), (2, "Pokémon: Été")]);
        assert_eq!(named_game("SONIC  ADVENTURE", &one), Some(1));
        assert_eq!(named_game("POKEMON ETE", &one), Some(2));
        assert_eq!(named_game("SONIC", &one), None);
        // The sequel writes the first game's name on its card too.
        let two = names(&[(1, "Sonic Adventure"), (3, "Sonic Adventure 2")]);
        assert_eq!(named_game("SONIC ADVENTURE", &two), None);
        let same = names(&[(1, "Doom"), (4, "DOOM")]);
        assert_eq!(named_game("Doom", &same), None);
    }

    #[test]
    fn a_download_is_named_by_where_the_converted_save_belongs() {
        let plain = "attachment; filename=\"a b.srm\"";
        assert_eq!(offered_name(plain, ""), "a b.srm");
        let both = "attachment; filename=\"x\"; filename*=UTF-8''Pok%C3%A9.srm";
        assert_eq!(offered_name(both, ""), "Poké.srm");
        assert_eq!(offered_name(both, "desmume/Game.dsv"), "Game.dsv");
        assert_eq!(offered_name("attachment; filename=../../etc", ""), "etc");
        assert_eq!(offered_name("", ""), "");
    }

    #[test]
    fn the_newest_save_of_a_slot_is_its_head() {
        let rows = [
            json!({"id": 1, "slot": "autosave", "updated_at": "2026-01-01"}),
            json!({"id": 2, "slot": "autosave", "updated_at": "2026-02-01"}),
            json!({"id": 3, "slot": null, "updated_at": "2026-03-01"}),
        ];
        assert_eq!(head_of(&rows, "autosave").unwrap()["id"], 2);
        assert_eq!(head_of(&rows, "").unwrap()["id"], 3);
        assert!(head_of(&rows, "deck").is_none());
    }

    /// Launches, saves and states all start from what this opens.
    #[test]
    fn a_game_opens_with_the_emulator_chosen_for_it() {
        use std::io::{Read, Write};
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("http://{}", listener.local_addr().unwrap());
        std::thread::spawn(move || {
            for mut stream in listener.incoming().flatten() {
                let mut buffer = [0u8; 8192];
                let read = stream.read(&mut buffer).unwrap_or(0);
                let asked = String::from_utf8_lossy(&buffer[..read]).into_owned();
                let path = asked.split(' ').nth(1).unwrap_or("");
                let answer = if path.starts_with("/api/platforms") {
                    json!([{"id": 3, "slug": "psx", "fs_slug": "psx", "name": "PlayStation"}])
                } else if path.starts_with("/api/users/me") {
                    json!({"id": 1, "username": "me"})
                } else {
                    let id = if path.contains("/8") { 8 } else { 7 };
                    json!({"id": id, "name": "Game", "platform_id": 3, "platform_slug": "psx",
                        "platform_fs_slug": "psx", "fs_name": "Game.chd",
                        "files": [{"file_name": "Game.chd", "is_top_level": true, "category": "game"}]})
                };
                let body = answer.to_string();
                let _ = write!(
                    stream,
                    "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\
                     Content-Length: {}\r\nConnection: close\r\n\r\n{body}",
                    body.len()
                );
            }
        });
        let dir = super::super::core::tests::temp_dir("game-opens");
        let core = std::sync::Arc::new(super::super::core::tests::core_for(&dir, &url));
        let choose = |body: Value| {
            super::super::emulation::choose_emulator_from(&core, "psx", &body).unwrap();
        };
        choose(json!({"emulator": "retroarch"}));
        choose(json!({"emulator": "duckstation", "rom": 7}));
        let opened = |id| Game::open(&core, id).unwrap().mapping;
        assert_eq!(opened(7)["launcher"], "duckstation");
        assert_eq!(opened(8)["launcher"], "retroarch");
        choose(json!({"emulator": "", "rom": 7}));
        assert_eq!(opened(7)["launcher"], "retroarch");
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn a_missing_device_is_not_a_missing_route() {
        let error =
            |status, detail: &str| RomMError::new("", status, json!({"detail": detail}), "");
        assert!(no_such_route(&error(404, "Not Found")));
        assert!(!no_such_route(&error(404, "Device not found")));
        assert!(!no_such_route(&error(500, "Not Found")));
    }
}
