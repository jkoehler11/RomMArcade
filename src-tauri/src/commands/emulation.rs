//! Emulators on this computer: installing, updating and choosing them, their
//! cores and their RetroAchievements accounts.  EmuLibrary does the work; this
//! module keeps the app's own part, which is the remembered choice, the saved
//! account and the last update check.

use std::collections::HashSet;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex, PoisonError};
use std::time::Duration;

use serde_json::{json, Map, Value};

use super::bios::add_bios_regions;
use super::core::{
    emulation_core, emulation_status_from, emulator_choice, int_of, require_emulation_core,
    CommandError, CoreState,
};
use crate::domain::cheevos::AccountStore;
use crate::domain::config::{py_string, truthy, ConfigStore};
use crate::domain::emulator_updates::EmulatorUpdates;
use crate::domain::launching;
use crate::native::emulibrary::{EmuLibrary, EmuLibraryError};
use crate::native::service::NativeService;

/// RomM keeps these as platforms of their own; the catalogue has one entry for
/// several of them.  The RomM slug says which emulator the family uses.
pub(super) const ARCADE_FAMILIES: &[(&str, &str, &str)] = &[
    ("mame", "arcade", "mame"),
    ("mame-advmame", "arcade", "mame"),
    ("fbneo", "arcade", "retroarch"),
    ("fba", "arcade", "retroarch"),
    ("naomi", "naomi", "flycast"),
    ("naomi2", "naomi2", "flycast"),
    ("naomigd", "naomigd", "flycast"),
    ("atomiswave", "atomiswave", "flycast"),
    ("triforce", "triforce", "dolphin"),
    ("daphne", "daphne", "retroarch"),
];

/// A family's emulator where this app runs.  Android has no MAME, and its
/// Flycast keeps the board BIOS where no other app can write: RetroArch runs
/// MAME's sets there, and the catalogue orders the emulators of Flycast's.
fn family_emulator(emulator: &'static str, android: bool) -> &'static str {
    match emulator {
        "mame" if android => "retroarch",
        "flycast" if android => "",
        other => other,
    }
}

pub struct EmulationState {
    pub updates: EmulatorUpdates,
    accounts: AccountStore,
    /// Jobs started here whose end nobody has acted on yet.
    running: Mutex<HashSet<String>>,
    /// Counts the changes to the emulators and cores.
    changes: AtomicU64,
    /// Emulators installed from their own APK, on Android.
    pub apks: super::apk::ApkJobs,
}

impl EmulationState {
    pub fn new(data_dir: &Path) -> Self {
        EmulationState {
            updates: EmulatorUpdates::new(data_dir.join("emulator-appimages.json")),
            accounts: AccountStore::new(data_dir.join("cheevos.json")),
            running: Mutex::new(HashSet::new()),
            changes: AtomicU64::new(0),
            apks: Default::default(),
        }
    }

    /// Moves with every change to the emulators, whoever made it.
    pub fn generation(&self) -> u64 {
        self.changes.load(Ordering::Relaxed)
    }

    pub fn changed(&self) {
        self.updates.invalidate();
        self.changes.fetch_add(1, Ordering::Relaxed);
    }

    /// Act on a finished job once, whoever sees it first: the page's poll or
    /// the thread that waits for it.
    fn note(&self, job: &Value) {
        let id = job["id"].as_str().unwrap_or("");
        let mut running = self.running.lock().unwrap_or_else(PoisonError::into_inner);
        if finished(job) && running.remove(id) {
            drop(running);
            self.changed();
        }
    }
}

fn finished(job: &Value) -> bool {
    matches!(
        job["state"].as_str(),
        Some("succeeded" | "failed" | "cancelled" | "planned")
    )
}

fn text(body: &Value, key: &str) -> String {
    let value = body.get(key).filter(|value| truthy(value));
    value.map(py_string).unwrap_or_default().trim().to_string()
}

fn flag(body: &Value, key: &str, default: bool) -> bool {
    body.get(key).map_or(default, truthy)
}

/// EmuLibrary's refusal with a status the page knows, its cause code and its
/// advice.  `doing` introduces an error that names no cause of its own.
pub(crate) fn refusal(error: EmuLibraryError, doing: &str) -> CommandError {
    let Some(code) = error.code else {
        return CommandError::new(
            502,
            format!("EmuLibrary could not {doing}: {}", error.message),
        );
    };
    let status = match code.as_str() {
        "CHEEVOS_LOGIN_REJECTED" => 401,
        "CHEEVOS_UNREACHABLE" | "CHEEVOS_BAD_RESPONSE" | "CORE_DOWNLOAD_FAILED" => 502,
        "CHEEVOS_FIELD_EMPTY" | "CHEEVOS_FIELD_INVALID" | "CORE_NAME_INVALID" => 400,
        "CORE_NOT_INSTALLED" => 404,
        code if code.ends_with("_NOT_FOUND") => 404,
        code if code.starts_with("LAYOUT_") => 400,
        _ => 409,
    };
    let mut out = CommandError::new(status, error.message);
    out.extra.insert("code".into(), json!(code));
    out.extra
        .insert("remediation".into(), json!(error.remediation));
    out
}

/// One platform as this computer plays it, or nothing for one the catalogue
/// does not know.  `chosen` replaces the remembered emulator.
pub fn platform_mapping(
    native: &NativeService,
    config: &ConfigStore,
    platform: &str,
    chosen: Option<&str>,
) -> Result<Option<Value>, EmuLibraryError> {
    let library = native.emulibrary()?;
    let requested = platform.trim();
    let slug = requested.to_lowercase();
    let family = ARCADE_FAMILIES.iter().find(|row| row.0 == slug);
    let id = family.map_or(requested, |row| row.1);
    let mut emulator = match chosen {
        Some(emulator) => emulator.to_string(),
        None => emulator_choice(config, native, requested),
    };
    if emulator.is_empty() {
        let android = cfg!(target_os = "android");
        emulator = family
            .map_or("", |row| family_emulator(row.2, android))
            .to_string();
    }
    let mut payload = json!({"platform": id});
    if !emulator.is_empty() {
        payload["emulator"] = json!(emulator);
    }
    let mut mapping = match library.call("platform_mapping", &payload) {
        Ok(mapping) if mapping.is_object() => mapping,
        Ok(_) => return Ok(None),
        Err(error) if error.code.as_deref() == Some("PLATFORM_NOT_FOUND") => return Ok(None),
        Err(error) => return Err(error),
    };
    if family.is_some() && requested != id {
        // A set dumped for FBNeo belongs in `roms/fbneo`, where RomM indexed
        // it, not in the folder another family's sets use.
        let folder = requested.replace('\\', "/");
        let folder = folder.trim_matches('/');
        let path = PathBuf::from(mapping["path"].as_str().unwrap_or(""));
        if let Some(root) = path.parent().filter(|root| !root.as_os_str().is_empty()) {
            let path = root.join(folder);
            mapping["dir"] = json!(folder);
            mapping["exists"] = json!(path.is_dir());
            mapping["path"] = json!(path.to_string_lossy());
        }
    }
    let platform_key = mapping
        .get("platform")
        .and_then(Value::as_str)
        .filter(|value| !value.is_empty())
        .unwrap_or(id)
        .to_lowercase();
    if let Some(rows) = mapping.get_mut("bios_status").and_then(Value::as_array_mut) {
        add_bios_regions(native, &platform_key, rows);
    }
    Ok(Some(mapping))
}

/// Make a platform row's `local` block this game's: the emulator chosen for the
/// game, when it has one, with the core, BIOS and folders that go with it.
/// `emulator_choice` stays the platform's.
pub fn apply_game_emulator(core: &CoreState, chosen: &str, slug: &str, local: &mut Value) {
    let config = core.status.config();
    if chosen.is_empty() || !local.is_object() || local["enabled"] == false {
        return;
    }
    let mapping = match platform_mapping(&core.native, config, slug, Some(chosen)) {
        Ok(Some(mapping)) => mapping,
        Ok(None) => return,
        Err(error) => {
            println!("rommarcade: EmuLibrary mapping failed for {slug}: {error}");
            return;
        }
    };
    // An emulator the library stopped listing leaves the platform's in place.
    if mapping["emulator"]["id"] != chosen {
        return;
    }
    let Value::Object(own) = public_mapping(&mapping, true) else {
        return;
    };
    for (key, value) in own {
        // The game's folder is the platform's, whatever plays it.
        if ![
            "emulator_choice",
            "installed_count",
            "exists",
            "dir",
            "path",
        ]
        .contains(&key.as_str())
        {
            local[key] = value;
        }
    }
    local["game_emulator"] = json!(chosen);
    local["fullscreen_flag"] = json!(!launching::flags_for(chosen).is_empty());
    local["ready"] = json!(truthy(&local["exists"]) && truthy(&local["launcher"]));
}

/// The mapping fields a page may rely on.
pub fn public_mapping(mapping: &Value, enabled: bool) -> Value {
    let string = |key: &str| json!(mapping[key].as_str().unwrap_or(""));
    let boolean = |key: &str, default: bool| json!(mapping.get(key).map_or(default, truthy));
    let list = |key: &str| {
        mapping
            .get(key)
            .filter(|v| v.is_array())
            .cloned()
            .unwrap_or(json!([]))
    };
    let mut out = Map::new();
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
        "states_root",
        "source",
    ] {
        out.insert(key.into(), string(key));
    }
    for (key, default) in [
        ("exists", false),
        ("launcher_ready", false),
        ("core_ready", true),
        ("core_required", false),
    ] {
        out.insert(key.into(), boolean(key, default));
    }
    for key in [
        "bios_required",
        "bios_missing",
        "bios_status",
        "storage_status",
        "storage_missing",
        "core_missing",
    ] {
        out.insert(key.into(), list(key));
    }
    let setup = mapping["emulator"].get("setup").filter(|v| v.is_array());
    out.insert("setup".into(), setup.cloned().unwrap_or(json!([])));
    let other_build = mapping["emulator"]["other_build"] == true;
    out.insert("other_build".into(), json!(other_build));
    let rows = mapping["emulators"].as_array().into_iter().flatten();
    let emulators: Vec<Value> = rows
        .filter_map(|row| {
            let id = row["id"].as_str().filter(|id| !id.is_empty())?;
            Some(json!({
                "id": id,
                "name": row["name"].as_str().filter(|name| !name.is_empty()).unwrap_or(id),
                "installed": row["installed"] == true,
                "install_state": row["install_state"].as_str().unwrap_or(""),
                "homepage": row["homepage"].as_str().unwrap_or(""),
                "fullscreen_flag": !launching::flags_for(id).is_empty(),
            }))
        })
        .collect();
    out.insert("emulators".into(), json!(emulators));
    out.insert("enabled".into(), json!(enabled));
    let ready = truthy(&mapping["exists"]) && truthy(&mapping["launcher"]);
    out.insert("ready".into(), json!(ready));
    Value::Object(out)
}

pub fn platform_from(core: &CoreState, platform: &str) -> Result<Value, CommandError> {
    let library = require_emulation_core(core)?;
    let doing = "inspect this platform";
    let mapping = platform_mapping(&core.native, core.status.config(), platform, None)
        .map_err(|error| refusal(error, doing))?;
    let Some(mapping) = mapping else {
        return Ok(json!({"platform": platform, "known": false}));
    };
    let mut out = json!({"known": true});
    for key in [
        "platform",
        "emulator",
        "emulators",
        "emulator_choice",
        "installed_count",
    ] {
        out[key] = mapping[key].clone();
    }
    if let Some(emulator) = mapping["emulator"]["id"].as_str() {
        let asked = json!({"platform": mapping["platform"], "emulator": emulator});
        out["bios"] = library
            .call("bios", &asked)
            .unwrap_or_else(|error| json!({"ready": false, "error": error.message, "groups": []}));
    }
    Ok(out)
}

/// Remember one platform's emulator, or clear it back to the library's pick.
/// With a `rom` it is that game's alone, and clearing it goes back to the
/// platform's.
pub fn choose_emulator_from(
    core: &CoreState,
    platform: &str,
    body: &Value,
) -> Result<Value, CommandError> {
    require_emulation_core(core)?;
    if platform.trim().is_empty() {
        return Err(CommandError::new(400, "A platform is required."));
    }
    let config = core.status.config();
    let mapped = |chosen: &str| {
        platform_mapping(&core.native, config, platform, Some(chosen))
            .map_err(|error| refusal(error, "inspect this platform"))?
            .ok_or_else(|| CommandError::new(404, "EmuLibrary does not know that platform."))
    };
    let requested = text(body, "emulator");
    let updated = mapped(&requested)?;
    let id = updated["platform"].as_str().unwrap_or(platform);
    let offered = updated["emulators"]
        .as_array()
        .is_some_and(|rows| rows.iter().any(|row| row["id"] == requested.as_str()));
    if !requested.is_empty() && !offered {
        let name = updated["name"].as_str().unwrap_or(id);
        return Err(CommandError::new(
            400,
            format!("{requested} is not an emulator EmuLibrary lists for {name}."),
        ));
    }
    if body.get("rom").is_some_and(|rom| !rom.is_null()) {
        let rom = int_of(body.get("rom"));
        if rom <= 0 {
            return Err(CommandError::new(400, "That is not a game."));
        }
        config
            .set_game_emulator(rom, &requested)
            .map_err(CommandError::from_config)?;
        return Ok(json!({"platform": id, "rom": rom, "game_emulator": requested}));
    }
    config
        .set_platform_emulator(id, &requested)
        .map_err(CommandError::from_config)?;
    let mapping = public_mapping(&updated, true);
    Ok(json!({
        "platform": id,
        "emulator": mapping["launcher"],
        "emulator_name": mapping["launcher_name"],
        "emulator_choice": requested,
        "emulator_installed": updated["emulator"]["installed"] == true,
        "emulators": mapping["emulators"],
        "mapping": mapping,
    }))
}

pub fn config_from(core: &CoreState, slug: &str) -> Result<Value, CommandError> {
    emulation_core(&core.native, core.status.config())?
        .call("config.render", &json!({"slug": slug}))
        .map_err(|error| refusal(error, "render this config"))
}

fn core_request(body: &Value) -> Result<Value, CommandError> {
    let (platform, name) = (text(body, "platform"), text(body, "core"));
    if platform.is_empty() || name.is_empty() {
        return Err(CommandError::new(400, "A platform and core are required."));
    }
    Ok(json!({
        "platform": platform, "core": name, "emulator": or_retroarch(text(body, "emulator")),
        "dry_run": false,
    }))
}

fn or_retroarch(emulator: String) -> String {
    if emulator.is_empty() {
        "retroarch".into()
    } else {
        emulator
    }
}

pub fn cores_from(core: &CoreState, platform: &str, emulator: &str) -> Result<Value, CommandError> {
    if platform.trim().is_empty() {
        return Err(CommandError::new(400, "A platform is required."));
    }
    let asked = json!({
        "platform": platform.trim(), "emulator": or_retroarch(emulator.trim().to_string()),
    });
    match emulation_core(&core.native, core.status.config())?.call("cores", &asked) {
        Err(error) if error.code.as_deref() == Some("PLATFORM_NOT_FOUND") => Ok(json!({
            "platform": platform, "emulator": asked["emulator"], "supported": false,
            "reason": "PLATFORM_NOT_FOUND", "installed": [], "preferred": [], "missing": [],
        })),
        result => result.map_err(|error| refusal(error, "inspect cores")),
    }
}

fn change_core(
    core: &CoreState,
    method: &str,
    request: &Value,
    doing: &str,
) -> Result<Value, CommandError> {
    let library = require_emulation_core(core)?;
    let result = library
        .call(method, request)
        .map_err(|error| refusal(error, doing))?;
    core.emulation.changed();
    let asked = json!({"platform": request["platform"], "emulator": request["emulator"]});
    let cores = library
        .call("cores", &asked)
        .map_err(|error| refusal(error, "inspect cores"))?;
    Ok(json!({"core": result, "cores": cores}))
}

pub fn install_core_from(core: &CoreState, body: &Value) -> Result<Value, CommandError> {
    let mut request = core_request(body)?;
    if !flag(body, "allow_download", false) {
        let mut error = CommandError::new(
            409,
            "Core installation downloads a binary from the Libretro buildbot; confirm the download first.",
        );
        let code = json!("CORE_DOWNLOAD_NOT_ALLOWED");
        error.extra.insert("code".into(), code);
        return Err(error);
    }
    request["force"] = json!(flag(body, "force", false));
    change_core(core, "core.install", &request, "install the core")
}

pub fn uninstall_core_from(core: &CoreState, body: &Value) -> Result<Value, CommandError> {
    let request = core_request(body)?;
    change_core(core, "core.uninstall", &request, "uninstall the core")
}

fn with_status(core: &CoreState, key: &str, value: Value) -> Value {
    let mut out = json!({"emulation": emulation_status_from(&core.native, core.status.config())});
    out[key] = value;
    out
}

/// Wait for a job, so what the app remembers is dropped even when no page asks.
fn follow(core: &Arc<CoreState>, library: &Arc<EmuLibrary>, job: &Value) {
    let Some(id) = job["id"].as_str().filter(|_| job["dry_run"] != true) else {
        return;
    };
    let mut running = core
        .emulation
        .running
        .lock()
        .unwrap_or_else(PoisonError::into_inner);
    running.insert(id.to_string());
    drop(running);
    core.emulation.note(job);
    if finished(job) {
        return;
    }
    let (core, library, asked) = (core.clone(), library.clone(), json!({"id": id}));
    std::thread::spawn(move || loop {
        std::thread::sleep(Duration::from_secs(2));
        match library.call("job", &asked) {
            Ok(job) if !finished(&job) => {}
            Ok(job) => return core.emulation.note(&job),
            Err(_) => return core.emulation.changed(),
        }
    });
}

pub fn install_from(core: &Arc<CoreState>, body: &Value) -> Result<Value, CommandError> {
    let library = require_emulation_core(core)?;
    let emulator = text(body, "emulator");
    if emulator.is_empty() {
        return Err(CommandError::new(400, "An emulator id is required."));
    }
    let mut request = json!({
        "emulator": emulator,
        "dry_run": flag(body, "dry_run", true),
        "allow_sudo": flag(body, "allow_sudo", false),
    });
    for key in ["method", "scope"] {
        let value = text(body, key);
        if !value.is_empty() {
            request[key] = json!(value);
        }
    }
    #[cfg(target_os = "android")]
    if request["dry_run"] == false {
        let answer = library
            .call("emulators", &json!({}))
            .map_err(|error| refusal(error, "list the emulators"))?;
        let method = text(body, "method");
        if let Some(apk) = super::apk::apk_of(&answer, &emulator, &method) {
            let job = super::apk::start(core, &emulator, apk)?;
            return Ok(with_status(core, "job", job));
        }
    }
    let job = library
        .call("install", &request)
        .map_err(|error| refusal(error, "start the install"))?;
    follow(core, &library, &job);
    Ok(with_status(core, "job", job))
}

pub fn uninstall_from(core: &CoreState, body: &Value) -> Result<Value, CommandError> {
    let library = require_emulation_core(core)?;
    let emulator = text(body, "emulator");
    if emulator.is_empty() {
        return Err(CommandError::new(400, "An emulator id is required."));
    }
    let mut request = json!({"emulator": emulator, "dry_run": flag(body, "dry_run", false)});
    let kind = text(body, "kind");
    if !kind.is_empty() {
        request["kind"] = json!(kind);
    }
    let result = library
        .call("uninstall", &request)
        .map_err(|error| refusal(error, "uninstall the emulator"))?;
    if request["dry_run"] == false {
        core.emulation.changed();
    }
    Ok(with_status(core, "uninstall", result))
}

pub fn jobs_from(core: &CoreState, limit: i64) -> Result<Value, CommandError> {
    let jobs = emulation_core(&core.native, core.status.config())?
        .call("jobs", &json!({"limit": limit.clamp(1, 100)}))
        .map_err(|error| refusal(error, "list install jobs"))?;
    for job in jobs["jobs"].as_array().into_iter().flatten() {
        core.emulation.note(job);
    }
    Ok(jobs)
}

pub fn job_from(core: &CoreState, id: &str) -> Result<Value, CommandError> {
    if let Some(job) = core.emulation.apks.get(id) {
        return Ok(json!({"job": job}));
    }
    let job = emulation_core(&core.native, core.status.config())?
        .call("job", &json!({"id": id}))
        .map_err(|error| refusal(error, "read this install job"))?;
    core.emulation.note(&job);
    Ok(json!({"job": job}))
}

// -- updates ---------------------------------------------------------------

pub fn updates_from(core: &CoreState, force: bool) -> Value {
    let updates = core.emulation.updates.check(force, || {
        core.native
            .emulibrary()
            .and_then(|library| library.call("emulators", &json!({})))
            .map_err(|error| error.message)
    });
    json!({"updates": updates})
}

pub fn update_from(core: &Arc<CoreState>, body: &Value) -> Result<Value, CommandError> {
    let library = require_emulation_core(core)?;
    let (emulator, wanted) = (text(body, "emulator"), text(body, "app_id"));
    if emulator.is_empty() {
        return Err(CommandError::new(400, "An emulator is required."));
    }
    let checked = updates_from(core, true);
    let row = checked["updates"]["updates"]
        .as_array()
        .into_iter()
        .flatten()
        .find(|row| {
            row["emulator"] == emulator.as_str()
                && (wanted.is_empty()
                    || row["app_id"] == wanted.as_str()
                    || row["path"] == wanted.as_str())
        });
    let Some(row) = row else {
        // The list the click came from is older than this machine.  The code
        // lets the window refresh instead of reporting a failure.
        let mut error =
            CommandError::new(409, format!("{emulator} is already on its latest release."));
        let code = json!("ALREADY_UP_TO_DATE");
        error.extra.insert("code".into(), code);
        return Err(error);
    };
    let mut request = json!({
        "emulator": emulator, "kind": row["kind"], "dry_run": flag(body, "dry_run", false),
    });
    match row["kind"].as_str() {
        Some("winget") => request["package_id"] = row["app_id"].clone(),
        Some("appimage") => {
            request["path"] = row["path"].clone();
            request["url"] = row["asset_url"].clone();
            request["sha256"] = row["asset_sha256"].clone();
            request["version"] = row["latest_version"].clone();
        }
        _ => request["app_id"] = row["app_id"].clone(),
    }
    let job = library
        .call("update", &request)
        .map_err(|error| refusal(error, "start the update"))?;
    follow(core, &library, &job);
    Ok(with_status(core, "job", job))
}

// -- RetroAchievements -------------------------------------------------------

fn cheevos(core: &CoreState, method: &str, payload: &Value) -> Result<Value, CommandError> {
    core.native
        .emulibrary()
        .map_err(|error| CommandError::new(409, error.message))?
        .call(method, payload)
        .map_err(|error| refusal(error, "reach the RetroAchievements settings"))
}

pub fn cheevos_from(core: &CoreState) -> Result<Value, CommandError> {
    let mut out = cheevos(core, "cheevos.status", &json!({}))?;
    out["account"] = core.emulation.accounts.summary();
    Ok(out)
}

pub fn cheevos_login_from(core: &CoreState, body: &Value) -> Result<Value, CommandError> {
    let stored = core.emulation.accounts.account();
    let or = |value: String, other: String| if value.is_empty() { other } else { value };
    let mut username = or(text(body, "username"), stored.username);
    // As typed: a space may be part of a password.
    let password = body["password"].as_str().unwrap_or("").to_string();
    let mut token = or(text(body, "token"), stored.token);
    if username.is_empty() || (password.is_empty() && token.is_empty()) {
        return Err(CommandError::new(
            400,
            "A RetroAchievements username and password are required.",
        ));
    }
    // The emulators keep a login token, not the password: exchange it once and
    // save only the token that comes back.
    let account = if !password.is_empty() {
        let asked = json!({"username": username, "password": password});
        Some(cheevos(core, "cheevos.connect", &asked)?)
    } else if flag(body, "verify", true) {
        let asked = json!({"username": username, "token": token});
        Some(
            cheevos(core, "cheevos.verify", &asked).map_err(|mut error| {
                if error.status == 401 {
                    error.error = format!(
                        "The saved RetroAchievements login token is no longer valid ({}). \
                     Enter your password to sign in again.",
                        error.error
                    );
                }
                error
            })?,
        )
    } else {
        None
    };
    if let Some(account) = account {
        username = or(text(&account, "username"), username);
        token = or(text(&account, "token"), token);
    }
    let dry_run = flag(body, "dry_run", false);
    let mut request = json!({"username": username, "token": token, "dry_run": dry_run});
    let emulator = text(body, "emulator");
    if !emulator.is_empty() {
        request["emulator"] = json!(emulator);
    }
    if let Some(hardcore) = body.get("hardcore").filter(|value| !value.is_null()) {
        request["hardcore"] = json!(truthy(hardcore));
    }
    let mut out = cheevos(core, "cheevos.login", &request)?;
    if dry_run {
        out["account"] =
            json!({"username": username, "token_set": !token.is_empty(), "legacy": false});
    } else {
        let saved = core.emulation.accounts.save(&username, &token);
        saved.map_err(|error| {
            CommandError::new(
                500,
                format!("The emulators are signed in, but the account could not be saved: {error}"),
            )
        })?;
        out["account"] = core.emulation.accounts.summary();
    }
    if let Some(out) = out.as_object_mut() {
        out.remove("login_token");
        out.remove("token");
    }
    Ok(out)
}

pub fn cheevos_logout_from(core: &CoreState, body: &Value) -> Result<Value, CommandError> {
    let emulator = text(body, "emulator");
    let (forget, dry_run) = (flag(body, "forget", false), flag(body, "dry_run", false));
    let mut out = json!({"emulators": []});
    if !emulator.is_empty() {
        let asked = json!({"emulator": emulator, "dry_run": dry_run});
        out = cheevos(core, "cheevos.logout", &asked)?;
    } else if !forget {
        // Forgetting the saved account does not sign an emulator out.
        return Err(CommandError::new(400, "An emulator is required."));
    }
    if forget && !dry_run {
        core.emulation.accounts.clear().map_err(|error| {
            CommandError::new(
                500,
                format!("The saved account could not be removed: {error}"),
            )
        })?;
    }
    out["account"] = core.emulation.accounts.summary();
    Ok(out)
}

// -- commands ----------------------------------------------------------------

/// These look at the disk, run programs or wait for a server: never on the
/// window's own thread.
pub(crate) async fn away<T: Send + 'static>(
    core: tauri::State<'_, Arc<CoreState>>,
    work: impl FnOnce(&Arc<CoreState>) -> Result<T, CommandError> + Send + 'static,
) -> Result<T, CommandError> {
    let core = core.inner().clone();
    tauri::async_runtime::spawn_blocking(move || work(&core))
        .await
        .map_err(|error| CommandError::new(500, format!("the request stopped: {error}")))?
}

macro_rules! commands {
    ($($name:ident($($arg:ident: $type:ty),*) => $work:expr;)*) => {$(
        #[tauri::command]
        pub async fn $name(
            core: tauri::State<'_, Arc<CoreState>>,
            $($arg: $type,)*
        ) -> Result<Value, CommandError> {
            #[allow(clippy::redundant_closure_call)]
            away(core, move |core| ($work)(core, $($arg),*)).await
        }
    )*};
}

type Core<'a> = &'a Arc<CoreState>;

commands! {
    core_emulation_platform(platform: String) =>
        |core: Core, platform: String| platform_from(core, &platform);
    core_emulation_choose_emulator(platform: String, body: Value) =>
        |core: Core, platform: String, body: Value| choose_emulator_from(core, &platform, &body);
    core_emulation_config(slug: String) => |core: Core, slug: String| config_from(core, &slug);
    core_emulation_cores(platform: String, emulator: String) =>
        |core: Core, platform: String, emulator: String| cores_from(core, &platform, &emulator);
    core_emulation_core_install(body: Value) =>
        |core: Core, body: Value| install_core_from(core, &body);
    core_emulation_core_uninstall(body: Value) =>
        |core: Core, body: Value| uninstall_core_from(core, &body);
    core_emulation_install(body: Value) => |core: Core, body: Value| install_from(core, &body);
    core_emulation_uninstall(body: Value) => |core: Core, body: Value| uninstall_from(core, &body);
    core_emulation_jobs(limit: i64) => |core: Core, limit: i64| jobs_from(core, limit);
    core_emulation_job(id: String) => |core: Core, id: String| job_from(core, &id);
    core_emulation_updates(force: bool) => |core: Core, force: bool| {
        Ok::<_, CommandError>(updates_from(core, force))
    };
    core_emulation_updates_check() => |core: Core| Ok::<_, CommandError>(updates_from(core, true));
    core_emulation_update(body: Value) => |core: Core, body: Value| update_from(core, &body);
    core_emulation_cheevos() => |core: Core| cheevos_from(core);
    core_emulation_cheevos_login(body: Value) =>
        |core: Core, body: Value| cheevos_login_from(core, &body);
    core_emulation_cheevos_logout(body: Value) =>
        |core: Core, body: Value| cheevos_logout_from(core, &body);
}

#[cfg(test)]
mod tests {
    use super::super::core::tests::{core_for, temp_dir};
    use super::*;

    fn core(name: &str) -> Arc<CoreState> {
        Arc::new(core_for(&temp_dir(name), "http://127.0.0.1:1"))
    }

    #[test]
    fn bios_rows_name_the_catalogue_region() {
        let core = core("bios-region");
        let config = core.status.config();
        let mapping = platform_mapping(&core.native, config, "psx", None)
            .unwrap()
            .unwrap();
        let statuses = mapping["bios_status"].as_array().unwrap();
        let row = statuses
            .iter()
            .find(|row| row["name"] == "scph5501.bin")
            .unwrap_or_else(|| panic!("scph5501.bin missing from {statuses:?}"));
        assert_eq!(row["region"], json!("US"));

        let bios =
            super::super::core::emulation_bios_from(&core.native, config, "psx", "").unwrap();
        let file = bios["groups"]
            .as_array()
            .unwrap()
            .iter()
            .flat_map(|group| group["files"].as_array().into_iter().flatten())
            .find(|file| file["name"] == "scph5501.bin")
            .expect("scph5501.bin in the BIOS scan");
        assert_eq!(file["region"], json!("US"));
    }

    #[test]
    fn a_remembered_emulator_is_the_launcher_until_it_is_cleared() {
        let core = core("emulation-choice");
        let choose = |platform: &str, emulator: &str| {
            choose_emulator_from(&core, platform, &json!({"emulator": emulator}))
        };
        let chosen = choose("playstation", "duckstation").unwrap();
        assert_eq!(chosen["platform"], "psx");
        assert_eq!(chosen["emulator"], "duckstation");
        assert_eq!(chosen["mapping"]["emulator_choice"], "duckstation");
        let row = chosen["emulators"]
            .as_array()
            .unwrap()
            .iter()
            .find(|row| row["id"] == "duckstation")
            .unwrap();
        assert_eq!(row["fullscreen_flag"], true);
        let info = platform_from(&core, "psx").unwrap();
        assert_eq!(info["emulator"]["id"], "duckstation");
        assert_eq!(info["emulator_choice"], "duckstation");
        assert!(info["bios"]["groups"].is_array());

        assert_eq!(choose("psx", "").unwrap()["emulator_choice"], "");
        assert_eq!(platform_from(&core, "psx").unwrap()["emulator_choice"], "");
        assert_eq!(choose("psx", "azahar").unwrap_err().status, 400);
        assert_eq!(choose("no-such-console", "").unwrap_err().status, 404);
        assert_eq!(
            platform_from(&core, "no-such-console").unwrap()["known"],
            false
        );
    }

    #[test]
    fn a_games_own_emulator_replaces_its_platforms_for_that_game() {
        let core = core("game-emulator");
        let choose = |body: Value| choose_emulator_from(&core, "psx", &body);
        choose(json!({"emulator": "retroarch"})).unwrap();
        let answer = choose(json!({"emulator": "duckstation", "rom": 7})).unwrap();
        assert_eq!(answer["game_emulator"], "duckstation");
        assert_eq!(
            platform_from(&core, "psx").unwrap()["emulator"]["id"],
            "retroarch"
        );

        let chosen = core.status.config().game_emulators();
        let config = core.status.config();
        let row = platform_mapping(&core.native, config, "psx", None)
            .unwrap()
            .unwrap();
        let platform = public_mapping(&row, true);
        let mut local = platform.clone();
        apply_game_emulator(&core, &chosen[&7], "psx", &mut local);
        assert_eq!(local["launcher"], "duckstation");
        assert_eq!(local["game_emulator"], "duckstation");
        assert_eq!(local["emulator_choice"], "retroarch");
        assert_eq!(local["path"], platform["path"]);

        // One the platform doesn't list leaves the platform's in place.
        let mut local = platform.clone();
        apply_game_emulator(&core, "azahar", "psx", &mut local);
        assert_eq!(local, platform);

        for body in [
            json!({"emulator": "azahar", "rom": 7}),
            json!({"emulator": "", "rom": 0}),
        ] {
            assert_eq!(choose(body).unwrap_err().status, 400);
        }
        choose(json!({"emulator": "", "rom": 7})).unwrap();
        assert!(config.game_emulators().is_empty());
        assert_eq!(
            platform_from(&core, "psx").unwrap()["emulator_choice"],
            "retroarch"
        );
    }

    #[test]
    fn an_arcade_family_keeps_its_folder_and_its_emulator() {
        let core = core("emulation-family");
        let mapped = |platform: &str| {
            platform_mapping(&core.native, core.status.config(), platform, None)
                .unwrap()
                .unwrap()
        };
        let fbneo = mapped("fbneo");
        assert_eq!(fbneo["platform"], "arcade");
        assert_eq!(fbneo["dir"], "fbneo");
        assert!(Path::new(fbneo["path"].as_str().unwrap()).ends_with("fbneo"));
        assert_eq!(fbneo["launcher"], "retroarch");
        assert_eq!(mapped("mame")["launcher"], "mame");
        assert_eq!(public_mapping(&fbneo, true)["enabled"], true);
        assert_eq!(mapped("naomi")["launcher"], "flycast");
    }

    #[test]
    fn android_uses_its_own_emulators_for_arcade_families() {
        assert_eq!(family_emulator("mame", false), "mame");
        assert_eq!(family_emulator("flycast", false), "flycast");
        assert_eq!(family_emulator("mame", true), "retroarch");
        assert_eq!(family_emulator("flycast", true), "");
        assert_eq!(family_emulator("dolphin", true), "dolphin");
    }

    #[test]
    fn refusals_carry_a_status_and_a_cause() {
        let core = core("emulation-refusals");
        let body = json!({"platform": "snes", "core": "snes9x"});
        let error = install_core_from(&core, &body).unwrap_err();
        assert_eq!(
            (error.status, &error.extra["code"]),
            (409, &json!("CORE_DOWNLOAD_NOT_ALLOWED"))
        );
        assert_eq!(
            uninstall_core_from(&core, &json!({})).unwrap_err().status,
            400
        );
        assert_eq!(cores_from(&core, "", "").unwrap_err().status, 400);
        assert_eq!(cores_from(&core, "snes", "").unwrap()["supported"], true);
        assert_eq!(cores_from(&core, "nope", "").unwrap()["supported"], false);
        let error = install_from(&core, &json!({"emulator": "nope"})).unwrap_err();
        assert_eq!(
            (error.status, &error.extra["code"]),
            (404, &json!("EMULATOR_NOT_FOUND"))
        );
        assert_eq!(uninstall_from(&core, &json!({})).unwrap_err().status, 400);
        assert_eq!(job_from(&core, "job_nope").unwrap_err().status, 404);
        assert_eq!(config_from(&core, "nope").unwrap_err().status, 404);
        let off = json!({"emulation": {"enabled": false}});
        core.status.config().update(&off).unwrap();
        let error = platform_from(&core, "psx").unwrap_err();
        assert_eq!(error.extra["code"], "emulation_off");
    }

    #[test]
    fn a_finished_job_is_acted_on_once() {
        let core = core("emulation-jobs");
        let changes = || core.emulation.generation();
        let job = json!({"id": "job_1", "state": "succeeded"});
        core.emulation.note(&job);
        assert_eq!(changes(), 0);
        core.emulation
            .running
            .lock()
            .unwrap()
            .insert("job_1".into());
        core.emulation
            .note(&json!({"id": "job_1", "state": "running"}));
        assert_eq!(changes(), 0);
        core.emulation.note(&job);
        core.emulation.note(&job);
        assert_eq!(changes(), 1);
    }

    #[test]
    fn the_saved_account_is_forgotten_without_touching_an_emulator() {
        let core = core("emulation-cheevos");
        let status = |result: Result<Value, CommandError>| result.unwrap_err().status;
        assert_eq!(status(cheevos_login_from(&core, &json!({}))), 400);
        assert_eq!(status(cheevos_logout_from(&core, &json!({}))), 400);
        core.emulation.accounts.save("me", "secret").unwrap();
        let page = cheevos_from(&core).unwrap();
        assert_eq!(page["account"]["username"], "me");
        assert!(page["accounts"].is_array());
        let forget = json!({"forget": true, "dry_run": true});
        let out = cheevos_logout_from(&core, &forget).unwrap();
        assert_eq!(out["account"]["token_set"], true);
        let out = cheevos_logout_from(&core, &json!({"forget": true})).unwrap();
        assert_eq!(out["account"]["token_set"], false);
    }
}
