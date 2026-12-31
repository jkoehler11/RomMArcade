//! Tauri commands for the Rust core domains (Phase 5 of #264).
//!
//! Each command wraps a pure function so contract tests can call it without a
//! Tauri runtime.  Errors carry the same `{error, status}` shape the HTTP
//! routes answer so the Vue transport can map either backend into `ApiError`.

use std::collections::HashMap;
use std::io::{Read, Seek, SeekFrom};
use std::path::PathBuf;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use serde::Serialize;
use serde_json::{json, Map, Value};

use crate::domain::config::{ConfigError, ConfigStore};
use crate::domain::downloads::DownloadManager;
use crate::domain::lock::OperatorLock;
use crate::domain::romm::{RomMClient, RomMError, CLIENT_ID, REQUESTED_SCOPES};
use crate::domain::state::StateStore;
use crate::domain::status::StatusService;
use crate::domain::updates::UpdateService;
use crate::native::emulibrary::EmuLibraryError;
use crate::native::service::NativeService;

use super::bios::add_bios_regions;

#[derive(Clone, Debug, Serialize)]
pub struct CommandError {
    pub status: u16,
    pub error: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub romm_status: Option<u16>,
    #[serde(flatten)]
    pub extra: Map<String, Value>,
}

impl CommandError {
    pub fn new(status: u16, message: impl Into<String>) -> Self {
        CommandError {
            status,
            error: message.into(),
            romm_status: None,
            extra: Map::new(),
        }
    }

    pub fn from_config(error: ConfigError) -> Self {
        CommandError::new(400, error.0)
    }

    pub fn from_romm(error: RomMError) -> Self {
        let status = if error.auth_failed() { 401 } else { 502 };
        CommandError {
            status,
            error: error.message,
            romm_status: Some(error.status),
            extra: Map::new(),
        }
    }
}

/// State shared by the Phase 5 commands.  Built once in `setup`/`run`.
pub struct CoreState {
    pub status: Arc<StatusService>,
    pub state: Arc<StateStore>,
    pub downloads: DownloadManager,
    pub updates: Arc<UpdateService>,
    pub pairings: Mutex<HashMap<String, (String, f64)>>,
    pub device_identifier: String,
    pub native: NativeService,
    pub notes: Mutex<NotesState>,
    /// The pending deep-link target: the last URL opened while the page loads.
    pub deeplinks: Mutex<Option<Value>>,
    /// The Big Picture unlock every mutating command asks about.
    pub operator: OperatorLock,
    /// Where fetched artwork is kept between runs.
    pub cache_dir: PathBuf,
    /// Where RomM keeps each listed track, for the stream and cover routes.
    pub music: super::music::MusicState,
    /// The active server's games.
    pub shelf: super::shelf::ShelfState,
    /// What the page plays, and the desktop's media keys for it.
    pub player: Arc<crate::domain::player::PlayerState>,
    /// The emulator update check, its jobs and the RetroAchievements account.
    pub emulation: super::emulation::EmulationState,
    /// The active server's platforms as this computer plays them.
    pub platforms: super::platforms::PlatformsState,
    pub uploads: super::uploads::UploadState,
    pub search: super::search::SearchState,
    pub saves: super::saves::SaveState,
    pub play: super::play::PlayState,
    /// Games sent here from RomM's own page.
    pub requests: super::requests::RequestState,
    /// The controllers, for the Big Picture page.
    pub pads: crate::domain::pads::PadBridge,
    pub facts: super::status::Facts,
}

#[derive(Default)]
pub struct NotesState {
    rows: HashMap<String, (Instant, Value)>,
    me: HashMap<String, (Instant, Value)>,
    writable: HashMap<String, bool>,
    achievements: HashMap<String, (Instant, Value)>,
    /// Where RomM keeps each listed collection's pictures.
    collection_art: HashMap<String, Value>,
}

fn now() -> f64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|duration| duration.as_secs_f64())
        .unwrap_or(0.0)
}

/// What RomM lists this device as: a phone's or TV's model, or the computer's
/// name.
pub(super) fn hostname() -> String {
    if cfg!(target_os = "android") {
        crate::arcades::phone_name()
    } else {
        crate::link::machine_name()
    }
}

impl CoreState {
    pub fn new() -> Self {
        let config = ConfigStore::new(None);
        let facts = super::status::Facts::at_start(&config);
        let status = Arc::new(StatusService::new(config));
        let data_dir = crate::domain::paths::data_dir();
        let (players, folder) = (status.clone(), data_dir.clone());
        let own = move || super::accounts::own_folder(players.config(), &folder);
        let known = status.clone();
        let servers = move || super::accounts::saved_servers(known.config());
        let state = Arc::new(StateStore::new(None).with_own(own).with_servers(servers));
        let downloads = DownloadManager::new(
            state.clone(),
            Some(crate::domain::paths::log_path()),
            Some(data_dir.join("transfers.json")),
            int_of(status.config().get().pointer("/downloads/concurrency")).clamp(0, 16) as usize,
        );
        let version = env!("ROMMARCADE_VERSION");
        let build = env!("ROMMARCADE_BUILD");
        let appimage = std::env::var("APPIMAGE").unwrap_or_default();
        let kind_override = std::env::var("ROMMARCADE_UPDATE_KIND").unwrap_or_default();
        let kind = crate::domain::updates::detect_kind(&kind_override, &appimage, true);
        let exe = std::env::current_exe()
            .map(|path| path.to_string_lossy().to_string())
            .unwrap_or_default();
        let updates = Arc::new(UpdateService::new(
            None,
            version,
            build,
            kind,
            if kind == "appimage" { &appimage } else { "" },
            &exe,
            data_dir.join("update-state.json"),
        ));
        let device_identifier = crate::domain::status::load_device_identifier(&data_dir);
        let saves = super::saves::SaveState::new(&data_dir);
        saves.settle(status.config());
        CoreState {
            status,
            state,
            downloads,
            updates,
            pairings: Mutex::new(HashMap::new()),
            device_identifier,
            native: NativeService::new(),
            notes: Mutex::new(NotesState::default()),
            deeplinks: Mutex::new(None),
            operator: OperatorLock::new(),
            cache_dir: crate::domain::paths::cache_dir(),
            music: Default::default(),
            player: Default::default(),
            shelf: Default::default(),
            emulation: super::emulation::EmulationState::new(&data_dir),
            platforms: Default::default(),
            uploads: Default::default(),
            search: Default::default(),
            saves,
            play: super::play::PlayState::new(&data_dir),
            requests: Default::default(),
            pads: Default::default(),
            facts,
        }
    }
}

impl CoreState {
    /// Publish the Tauri resource directory so the native core is found in a
    /// bundled install (Linux AppImage and Windows installer alike).
    pub fn set_resource_dir(&self, dir: PathBuf) {
        self.native.set_resource_dir(dir);
    }
}

impl Default for CoreState {
    fn default() -> Self {
        Self::new()
    }
}

/// `_mask_one`: a server profile with any secret replaced by eight bullets,
/// like the server routes answer.
pub fn mask_one(server: &Value) -> Value {
    let mut out = server.clone();
    if let Some(map) = out.as_object_mut() {
        if let Some(Value::Object(auth)) = map.get_mut("auth") {
            for key in ["token", "password"] {
                if let Some(value) = auth.get(key) {
                    let present = match value {
                        Value::String(text) => !text.is_empty(),
                        Value::Null => false,
                        _ => true,
                    };
                    if present {
                        auth.insert(key.to_string(), json!("\u{2022}".repeat(8)));
                        auth.insert("has_secret".to_string(), json!(true));
                    }
                }
            }
        }
    }
    out
}

// -- config / servers -----------------------------------------------------

pub fn config_get_payload(status: &StatusService, fresh: bool) -> Value {
    status.config_payload(fresh)
}

pub fn servers_list_payload(status: &StatusService) -> Value {
    let config = status.config();
    let masked = config.masked();
    let servers: Vec<Value> = masked
        .get("servers")
        .and_then(Value::as_array)
        .map(|items| items.iter().map(mask_one).collect())
        .unwrap_or_default();
    let active = config
        .get()
        .get("active_server")
        .cloned()
        .unwrap_or(Value::Null);
    json!({"servers": servers, "active": active})
}

pub fn servers_add_payload(status: &StatusService, body: &Value) -> Result<Value, CommandError> {
    let text = |key: &str| -> String {
        body.get(key)
            .filter(|value| !value.is_null())
            .map(crate::domain::config::py_string)
            .unwrap_or_default()
    };
    let url = text("url");
    let name = text("name");
    let auth = body.get("auth").filter(|value| !value.is_null());
    let activate = body
        .get("activate")
        .map(crate::domain::config::truthy)
        .unwrap_or(true);
    let kept = status.config().server_at(&url);
    if kept.is_some_and(|kept| super::accounts::has_accounts(&kept)) {
        let message = "This server is already set up with several accounts. Change them in \
                       Settings, Server.";
        return Err(CommandError::new(409, message));
    }
    let server = status
        .config()
        .add_server(&url, auth, &name, activate, None)
        .map_err(CommandError::from_config)?;
    Ok(json!({"server": mask_one(&server)}))
}

pub fn servers_remove_payload(
    status: &StatusService,
    server_id: &str,
) -> Result<Value, CommandError> {
    status
        .config()
        .remove_server(server_id)
        .map_err(CommandError::from_config)?;
    Ok(json!({"ok": true}))
}

pub fn servers_activate_payload(
    status: &StatusService,
    server_id: &str,
) -> Result<Value, CommandError> {
    let server = status
        .config()
        .activate_server(server_id)
        .map_err(CommandError::from_config)?;
    Ok(json!({"server": mask_one(&server), "status": status.server_status(true)}))
}

/// Android 17 asks the player before an app reaches their own network.  Ask
/// when the RomM server is on it, and only then.
fn ask_for_home_network(url: &str) {
    let home = crate::domain::config::normalize_url(url).is_ok_and(|url| is_home_address(&url));
    #[cfg(target_os = "android")]
    if home {
        crate::android::local_network(true);
    }
    #[cfg(not(target_os = "android"))]
    let _ = home;
}

fn is_home_address(url: &str) -> bool {
    let Some(host) = reqwest::Url::parse(url)
        .ok()
        .and_then(|url| url.host_str().map(str::to_lowercase))
    else {
        return false;
    };
    if let Ok(address) = host.parse::<std::net::Ipv4Addr>() {
        return address.is_private() || address.is_link_local();
    }
    let home = [".local", ".lan", ".home", ".internal", ".home.arpa"];
    !host.contains('.') && host != "localhost" || home.iter().any(|end| host.ends_with(end))
}

pub fn config_test_payload(status: &StatusService, body: &Value) -> Result<Value, CommandError> {
    let url = body
        .get("url")
        .and_then(Value::as_str)
        .unwrap_or("")
        .trim()
        .to_string();
    ask_for_home_network(&url);
    let mut auth = body.get("auth").filter(|value| !value.is_null()).cloned();
    let active = status.config().active_server().unwrap_or(Value::Null);
    let same_url = |left: &str, right: &str| -> bool {
        match (
            crate::domain::config::normalize_url(left),
            crate::domain::config::normalize_url(right),
        ) {
            (Ok(a), Ok(b)) => a == b,
            _ => false,
        }
    };
    let mut url = url;
    if !url.is_empty() && auth.is_none() {
        if let Some(active_url) = active.get("url").and_then(Value::as_str) {
            if same_url(active_url, &url) {
                auth = active.get("auth").cloned();
            }
        }
    }
    if url.is_empty() {
        if let Some(active_url) = active
            .get("url")
            .and_then(Value::as_str)
            .filter(|value| !value.is_empty())
        {
            url = active_url.to_string();
            if auth.is_none() {
                auth = active.get("auth").cloned();
            }
        }
    }
    if url.is_empty() {
        return Err(CommandError::new(400, "A server URL is required."));
    }
    let tls_verify = active
        .get("tls_verify")
        .map(crate::domain::config::truthy)
        .unwrap_or(true);
    let client = RomMClient::new(
        &url,
        auth.or_else(|| Some(json!({"mode": "none"}))),
        tls_verify,
        None,
    )
    .map_err(CommandError::from_config)?;
    let probe = client.probe().map_err(CommandError::from_romm)?;
    Ok(json!({"ok": true, "server": probe}))
}

pub fn pair_start_payload(state: &CoreState, body: &Value) -> Result<Value, CommandError> {
    let url = body
        .get("url")
        .and_then(Value::as_str)
        .unwrap_or("")
        .trim()
        .to_string();
    if url.is_empty() {
        return Err(CommandError::new(400, "A server URL is required."));
    }
    ask_for_home_network(&url);
    if body
        .get("account")
        .is_some_and(crate::domain::config::truthy)
    {
        // Said now: once the code is approved it is too late to refuse.
        super::accounts::ready_for_another(state.status.config(), &url)?;
    }
    let client = RomMClient::new(&url, Some(json!({"mode": "none"})), true, None)
        .map_err(CommandError::from_config)?;
    let name = body
        .get("name")
        .and_then(Value::as_str)
        .filter(|value| !value.trim().is_empty())
        .map(str::to_string)
        .unwrap_or_else(hostname);
    let platform = if cfg!(target_os = "windows") {
        "windows"
    } else if cfg!(target_os = "macos") {
        "macos"
    } else {
        "linux"
    };
    let payload = json!({
        "client_device_identifier": state.device_identifier,
        "name": name,
        "client": CLIENT_ID,
        "platform": platform,
        "client_version": env!("ROMMARCADE_VERSION"),
        "requested_scopes": REQUESTED_SCOPES,
    });
    let data = client
        .device_init(&payload)
        .map_err(CommandError::from_romm)?;
    let device_code = data
        .get("device_code")
        .and_then(Value::as_str)
        .filter(|value| !value.is_empty())
        .ok_or_else(|| CommandError::new(502, "The server did not start a device pairing."))?
        .to_string();
    state
        .pairings
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
        .insert(device_code.clone(), (url.clone(), now()));
    let base = client.base_url.clone();
    let verification = data
        .get("verification_path")
        .and_then(Value::as_str)
        .filter(|value| !value.is_empty())
        .unwrap_or("/pair/device");
    let complete = data
        .get("verification_path_complete")
        .and_then(Value::as_str)
        .unwrap_or("");
    let verification_url = format!(
        "{}{}",
        base,
        if complete.is_empty() {
            verification
        } else {
            complete
        }
    );
    Ok(json!({
        "device_code": device_code,
        "user_code": data.get("user_code").cloned().unwrap_or(Value::Null),
        "verification_path": verification,
        "verification_url": verification_url,
        "expires_in": data.get("expires_in").cloned().unwrap_or(Value::Null),
        "interval": data
            .get("interval")
            .filter(|value| crate::domain::config::truthy(value))
            .cloned()
            .unwrap_or(json!(5)),
        "server": base,
    }))
}

fn detail_of(error: &RomMError) -> String {
    match &error.detail {
        Value::Object(map) => map
            .get("detail")
            .map(|value| match value {
                Value::String(text) => text.clone(),
                other => other.to_string(),
            })
            .unwrap_or_default(),
        Value::String(text) => text.clone(),
        _ => String::new(),
    }
}

pub fn pair_poll_payload(state: &CoreState, body: &Value) -> Result<Value, CommandError> {
    let device_code = body
        .get("device_code")
        .and_then(Value::as_str)
        .unwrap_or("")
        .trim()
        .to_string();
    if device_code.is_empty() {
        return Err(CommandError::new(400, "A device_code is required."));
    }
    let pending_url = state
        .pairings
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
        .get(&device_code)
        .map(|(url, _)| url.clone());
    let url = body
        .get("url")
        .and_then(Value::as_str)
        .filter(|value| !value.is_empty())
        .map(str::to_string)
        .or(pending_url)
        .unwrap_or_default();
    if url.is_empty() {
        return Err(CommandError::new(
            400,
            "The pairing session expired. Start again.",
        ));
    }
    let client = RomMClient::new(&url, Some(json!({"mode": "none"})), true, None)
        .map_err(CommandError::from_config)?;
    // Another player for this server, or a new sign-in for one of several.
    let kept = state.status.config().server_at(&url);
    let another = body
        .get("account")
        .is_some_and(crate::domain::config::truthy);
    let players = kept.filter(|kept| another || super::accounts::has_accounts(kept));
    if players.is_some() {
        // The code is good for one answer, so nothing may refuse after it.
        drop(state.play.hold_still()?);
    }
    let data = match client.device_token(&device_code) {
        Ok(data) => data,
        Err(error) => {
            let mut detail = detail_of(&error);
            if detail.is_empty() && error.status == 400 {
                detail = error.message.clone();
            }
            if detail == "authorization_pending" || detail == "slow_down" {
                return Ok(json!({"status": "pending", "detail": detail}));
            }
            if detail == "access_denied" {
                return Ok(json!({"status": "denied"}));
            }
            if detail == "expired_token" {
                state
                    .pairings
                    .lock()
                    .unwrap_or_else(|poisoned| poisoned.into_inner())
                    .remove(&device_code);
                return Ok(json!({"status": "expired"}));
            }
            return Err(CommandError::from_romm(error));
        }
    };
    let token = data
        .get("access_token")
        .and_then(Value::as_str)
        .filter(|value| !value.is_empty());
    let Some(token) = token else {
        return Ok(json!({"status": "pending"}));
    };
    let auth_client = RomMClient::new(
        &url,
        Some(json!({"mode": "token", "token": token})),
        true,
        None,
    )
    .map_err(CommandError::from_config)?;
    let me = auth_client.me().map_err(CommandError::from_romm)?;
    if let Some(server) = players {
        let auth = json!({"mode": "token", "token": token});
        super::accounts::add(state, &server, &auth)?;
        return Ok(json!({"status": "approved", "user": {
            "id": me["id"], "username": me["username"], "role": me["role"],
        }}));
    }
    let username = me
        .get("username")
        .and_then(Value::as_str)
        .filter(|value| !value.is_empty())
        .map(str::to_string)
        .unwrap_or_else(hostname);
    let server = state
        .status
        .config()
        .add_server(
            &url,
            Some(&json!({"mode": "token", "token": token})),
            &username,
            true,
            None,
        )
        .map_err(CommandError::from_config)?;
    state
        .pairings
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
        .remove(&device_code);
    Ok(json!({
        "status": "approved",
        "server": mask_one(&server),
        "user": {
            "id": me.get("id").cloned().unwrap_or(Value::Null),
            "username": me.get("username").cloned().unwrap_or(Value::Null),
            "role": me.get("role").cloned().unwrap_or(Value::Null),
        },
        "scopes": data
            .get("scopes")
            .filter(|value| crate::domain::config::truthy(value))
            .cloned()
            .unwrap_or_else(|| json!([])),
    }))
}

// -- downloads ------------------------------------------------------------

pub fn downloads_list_payload(state: &CoreState) -> Value {
    json!({"downloads": state.downloads.list()})
}

pub fn downloads_cancel_payload(state: &CoreState, job_id: &str) -> Result<Value, CommandError> {
    match state.downloads.cancel(job_id) {
        Some(job) => Ok(json!({"download": job})),
        None => Err(CommandError::new(404, "No such download.")),
    }
}

pub fn downloads_clear_payload(state: &CoreState) -> Value {
    let removed = state.downloads.clear_finished();
    let mut payload = downloads_list_payload(state);
    payload["cleared"] = json!(removed);
    payload
}

// -- updates --------------------------------------------------------------

pub fn update_get_payload(state: &CoreState) -> Value {
    json!({"update": state.updates.snapshot()})
}

pub fn update_check_payload(state: &CoreState, body: &Value) -> Value {
    let force = body
        .get("force")
        .map(crate::domain::config::truthy)
        .unwrap_or(true);
    json!({"update": state.updates.check(force)})
}

/// `POST /api/update/install`.
pub fn update_install_payload(
    core: &CoreState,
    exit: impl FnOnce() + Send + 'static,
) -> Result<Value, CommandError> {
    core.updates
        .install(core.downloads.active(), exit)
        .map(|update| json!({"update": update}))
        .map_err(|message| CommandError::new(409, message))
}

pub fn update_dismiss_payload(state: &CoreState, version: &str) -> Value {
    json!({"update": state.updates.dismiss(version)})
}

// -- emulation -----------------------------------------------------------

/// The switch in Settings.  The code tells the page it is ours, not RomM's.
fn emulation_off() -> CommandError {
    let mut error = CommandError::new(
        409,
        "Emulator management is turned off. Turn it back on in Settings, Emulators.",
    );
    error
        .extra
        .insert("code".to_string(), json!("emulation_off"));
    error
}

fn emulation_enabled(config: &ConfigStore) -> bool {
    config
        .get()
        .get("emulation")
        .and_then(|section| section.get("enabled"))
        .map(crate::domain::config::truthy)
        .unwrap_or(true)
}

pub fn emulation_status_payload(config: &ConfigStore, library: &Value) -> Value {
    let enabled = emulation_enabled(config);
    let available = library
        .get("available")
        .map(crate::domain::config::truthy)
        .unwrap_or(false);
    let (provider, reason) = if !enabled {
        ("off", "Emulator management is off.".to_string())
    } else if !available {
        let reason = library
            .get("error")
            .and_then(Value::as_str)
            .filter(|text| !text.trim().is_empty())
            .unwrap_or("EmuLibrary is unavailable.")
            .to_string();
        ("unavailable", reason)
    } else {
        ("emulibrary", String::new())
    };
    json!({
        "enabled": enabled,
        "provider": provider,
        "reason": reason,
        "emulibrary": library,
    })
}

/// `GET /api/emulation`: the native core's status in the shape Python's
/// `emulation_status()` answers (enabled switch, provider and its reason).
pub fn emulation_status_from(native: &NativeService, config: &ConfigStore) -> Value {
    let library = match native.emulibrary() {
        Ok(core) => match core.call("status", &json!({})) {
            Ok(mut value) => {
                if let Some(map) = value.as_object_mut() {
                    let native_version = map.get("version").cloned().unwrap_or(json!(""));
                    map.insert("native_version".to_string(), native_version);
                }
                value
            }
            Err(error) => json!({"available": false, "version": "", "error": error.message}),
        },
        Err(error) => json!({"available": false, "version": "", "error": error.message}),
    };
    emulation_status_payload(config, &library)
}

pub(crate) fn require_emulation_core(
    core: &CoreState,
) -> Result<Arc<crate::native::emulibrary::EmuLibrary>, CommandError> {
    let config = core.status.config();
    if !emulation_enabled(config) {
        return Err(emulation_off());
    }
    let library = core
        .native
        .emulibrary()
        .map_err(|error| CommandError::new(409, error.message))?;
    match library.call("status", &json!({})) {
        Ok(status) => {
            let available = status
                .get("available")
                .map(crate::domain::config::truthy)
                .unwrap_or(false);
            if !available {
                let reason = status
                    .get("error")
                    .and_then(Value::as_str)
                    .filter(|text| !text.trim().is_empty())
                    .unwrap_or("EmuLibrary is unavailable.")
                    .to_string();
                return Err(CommandError::new(409, reason));
            }
        }
        Err(error) => return Err(CommandError::new(409, error.message)),
    }
    Ok(library)
}

fn input_mapping(
    library: &crate::native::emulibrary::EmuLibrary,
    platform: &str,
) -> Result<Option<Value>, CommandError> {
    match library.call("platform_mapping", &json!({"platform": platform})) {
        Ok(value) if value.is_object() => Ok(Some(value)),
        Ok(_) => Ok(None),
        Err(error) if error.code.as_deref() == Some("PLATFORM_NOT_FOUND") => Ok(None),
        Err(error) => Err(CommandError::new(
            502,
            format!(
                "EmuLibrary could not inspect this platform: {}",
                error.message
            ),
        )),
    }
}

/// The emulator `platform_info` picks for `/api/emulation/input`: the remembered
/// choice when the catalogue still offers it, otherwise the first installed
/// emulator in catalogue order, otherwise the platform's default.
fn chosen_input_emulator(mapping: &Value, preferred: &str) -> (String, String) {
    let rows: Vec<&Value> = mapping
        .get("emulators")
        .and_then(Value::as_array)
        .map(|rows| rows.iter().collect())
        .unwrap_or_default();
    let row_id = |row: &Value| {
        row.get("id")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string()
    };
    let row_name = |row: &Value| {
        let id = row_id(row);
        row.get("name")
            .and_then(Value::as_str)
            .filter(|name| !name.is_empty())
            .unwrap_or(&id)
            .to_string()
    };
    if !preferred.is_empty() {
        if let Some(row) = rows.iter().find(|row| row_id(row) == preferred) {
            return (row_id(row), row_name(row));
        }
    }
    if let Some(row) = rows.iter().find(|row| {
        row.get("installed")
            .map(crate::domain::config::truthy)
            .unwrap_or(false)
    }) {
        return (row_id(row), row_name(row));
    }
    let launcher = mapping
        .get("launcher")
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_string();
    let launcher_name = mapping
        .get("launcher_name")
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_string();
    if !launcher.is_empty() {
        if let Some(row) = rows.iter().find(|row| row_id(row) == launcher) {
            return (row_id(row), row_name(row));
        }
    }
    if let Some(row) = rows.first() {
        return (row_id(row), row_name(row));
    }
    (launcher, launcher_name)
}

fn input_py_text(value: Option<&Value>) -> String {
    match value {
        None | Some(Value::Null) | Some(Value::Bool(false)) => String::new(),
        Some(Value::String(text)) => text.clone(),
        Some(Value::Number(number)) => number.to_string(),
        Some(Value::Bool(true)) => "True".to_string(),
        Some(other) => other.to_string(),
    }
}

/// `GET /api/emulation/input`: the platform's emulator and whether a connected
/// pad is bound to Azahar's config.
pub fn emulation_input_from(core: &CoreState, platform: &str) -> Result<Value, CommandError> {
    if platform.is_empty() {
        return Err(CommandError::new(400, "A platform is required."));
    }
    let library = require_emulation_core(core)?;
    let mapping = input_mapping(&library, platform)?;
    let (platform_out, emulator_id, emulator_name) = match mapping {
        None => (platform.to_string(), String::new(), String::new()),
        Some(mapping) => {
            let preferred = emulator_choice(core.status.config(), &core.native, platform);
            let (id, name) = chosen_input_emulator(&mapping, &preferred);
            let canonical = mapping
                .get("platform")
                .and_then(Value::as_str)
                .filter(|text| !text.is_empty())
                .unwrap_or(platform)
                .to_string();
            (canonical, id, name)
        }
    };
    let supported = emulator_id == "azahar";
    let pads_seen = crate::domain::inputs::pads();
    let input = if supported {
        crate::domain::inputs::azahar_input_status(None)
    } else {
        let subject = if emulator_name.is_empty() {
            "This emulator".to_string()
        } else {
            emulator_name.clone()
        };
        json!({
            "ready": false,
            "reason": format!(
                "{subject} keeps its own controller settings; RomMArcade only binds Azahar's pad for you."
            ),
            "config": "",
            "profile": "",
            "profiles": [],
        })
    };
    Ok(json!({
        "platform": platform_out,
        "emulator": emulator_id,
        "emulator_name": emulator_name,
        "supported": supported,
        "pads": pads_seen,
        "input": input,
    }))
}

/// `POST /api/emulation/input`: write and select Azahar's pad profile now.
pub fn emulation_prepare_input_from(core: &CoreState, body: &Value) -> Result<Value, CommandError> {
    let platform = input_py_text(body.get("platform"));
    if !platform.is_empty() {
        let library = require_emulation_core(core)?;
        if let Some(mapping) = input_mapping(&library, &platform)? {
            let preferred = emulator_choice(core.status.config(), &core.native, &platform);
            let (emulator_id, emulator_name) = chosen_input_emulator(&mapping, &preferred);
            if !emulator_id.is_empty() && emulator_id != "azahar" {
                let name = if emulator_name.is_empty() {
                    emulator_id
                } else {
                    emulator_name
                };
                return Err(CommandError::new(
                    409,
                    format!("{name} does not take a pad profile from RomMArcade."),
                ));
            }
        }
    }
    let mut result = crate::domain::inputs::ensure_azahar_pad(
        None,
        true,
        Some(&crate::domain::paths::data_dir()),
    );
    if let Some(map) = result.as_object_mut() {
        map.insert("pads".to_string(), json!(crate::domain::inputs::pads()));
    }
    Ok(json!({"input": result}))
}

/// `GET /api/emulation/layout`: the same refusals Python's
/// `require_emulation()` gives before it asks the core for the layout.
pub fn emulation_layout_from(
    native: &NativeService,
    config: &ConfigStore,
) -> Result<Value, CommandError> {
    if !emulation_enabled(config) {
        return Err(emulation_off());
    }
    let core = native
        .emulibrary()
        .map_err(|error| CommandError::new(409, error.message))?;
    core.call("layout", &json!({})).map_err(|error| {
        CommandError::new(
            502,
            format!("EmuLibrary could not read the layout: {}", error.message),
        )
    })
}

fn platform_id_for(native: &NativeService, platform: &str) -> String {
    native
        .emulibrary()
        .ok()
        .and_then(|core| {
            core.call("platform_mapping", &json!({"platform": platform}))
                .ok()
        })
        .and_then(|mapping| {
            mapping
                .get("platform")
                .and_then(Value::as_str)
                .map(str::to_string)
        })
        .unwrap_or_default()
}

/// The emulator this installation remembers for one platform
/// (`emulation.platform_emulators`, keyed by the native platform id or the
/// lowercase slug).  Empty means the library picks.
pub(crate) fn emulator_choice(
    config: &ConfigStore,
    native: &NativeService,
    platform: &str,
) -> String {
    let cfg = config.get();
    let Some(table) = cfg
        .get("emulation")
        .and_then(|section| section.get("platform_emulators"))
        .and_then(Value::as_object)
    else {
        return String::new();
    };
    if table.is_empty() {
        return String::new();
    }
    let candidates = [
        platform_id_for(native, platform),
        platform.trim().to_lowercase(),
    ];
    for candidate in candidates {
        if candidate.is_empty() {
            continue;
        }
        if let Some(value) = table.get(&candidate).and_then(Value::as_str) {
            if !value.is_empty() {
                return value.to_string();
            }
        }
    }
    String::new()
}

fn launch_plan_error(error: EmuLibraryError) -> CommandError {
    if error.code.as_deref() == Some("PLATFORM_NOT_FOUND") {
        let mut failure = CommandError::new(404, error.message);
        failure
            .extra
            .insert("code".to_string(), json!("PLATFORM_NOT_FOUND"));
        failure.extra.insert("details".to_string(), json!({}));
        failure.extra.insert("remediation".to_string(), Value::Null);
        return failure;
    }
    CommandError::new(
        409,
        format!(
            "EmuLibrary could not build a launch plan: {}",
            error.message
        ),
    )
}

/// `GET /api/emulation/launch-plan`: the native plan, with Python's fallback to
/// the default emulator when the chosen one is missing and a default plan is
/// available.
pub fn emulation_launch_plan_from(
    native: &NativeService,
    config: &ConfigStore,
    args: &Value,
) -> Result<Value, CommandError> {
    let text = |key: &str| {
        args.get(key)
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string()
    };
    let platform = text("platform");
    let rom_path = text("rom_path");
    if platform.trim().is_empty() || rom_path.trim().is_empty() {
        return Err(CommandError::new(
            400,
            "platform and rom_path are required.",
        ));
    }
    if !emulation_enabled(config) {
        return Err(emulation_off());
    }
    let core = native
        .emulibrary()
        .map_err(|error| CommandError::new(409, error.message))?;
    let mut emulator = text("emulator");
    if emulator.trim().is_empty() {
        emulator = emulator_choice(config, native, &platform);
    }
    let requested_core = text("core");
    let rom_uri = text("rom_uri");
    let payload = launch_plan_payload(&platform, &rom_path, &emulator, &requested_core, &rom_uri);
    let first = core
        .call("launch_plan", &payload)
        .map_err(launch_plan_error)?;
    if first
        .get("available")
        .map(crate::domain::config::truthy)
        .unwrap_or(false)
    {
        return Ok(first);
    }
    let reason = first.get("reason").and_then(Value::as_str).unwrap_or("");
    if reason == "EMULATOR_NOT_INSTALLED" || reason == "CORE_REQUIRED" {
        if let Ok(alternative) = core.call("launch_plan", &launch_plan_fallback(&payload)) {
            if alternative
                .get("available")
                .map(crate::domain::config::truthy)
                .unwrap_or(false)
            {
                return Ok(alternative);
            }
        }
    }
    Ok(first)
}

/// The request EmuLibrary's `launch_plan` reads.  On Android the front end
/// passes `rom_uri`, the `content://` link it grants for the launch; an
/// emulator that reads games through the Storage Access Framework will not
/// start without it.
fn launch_plan_payload(
    platform: &str,
    rom_path: &str,
    emulator: &str,
    core: &str,
    rom_uri: &str,
) -> Value {
    let mut payload = json!({"platform": platform, "rom_path": rom_path});
    if !emulator.trim().is_empty() {
        payload["emulator"] = json!(emulator);
    }
    if !core.trim().is_empty() {
        payload["core"] = json!(core);
    }
    if !rom_uri.trim().is_empty() {
        payload["rom_uri"] = json!(rom_uri);
    }
    payload
}

/// Retry with the default emulator: drop the chosen emulator and core, keep
/// every other field the launch needs, including the Android content URI.
fn launch_plan_fallback(payload: &Value) -> Value {
    let mut out = json!({
        "platform": payload["platform"],
        "rom_path": payload["rom_path"],
    });
    if let Some(uri) = payload.get("rom_uri") {
        out["rom_uri"] = uri.clone();
    }
    out
}

/// `PUT /api/emulation/layout`: native `layout.set` with Python's `create`
/// coercion.  The sidecar reopens its native handle on the next request when
/// the layout config changes (`EmuLibraryService._sync_native`).
pub fn emulation_layout_set_from(
    native: &NativeService,
    config: &ConfigStore,
    body: &Value,
) -> Result<Value, CommandError> {
    if !emulation_enabled(config) {
        return Err(emulation_off());
    }
    let core = native
        .emulibrary()
        .map_err(|error| CommandError::new(409, error.message))?;
    let mut payload = body.as_object().cloned().unwrap_or_default();
    let create = payload
        .get("create")
        .map(crate::domain::config::truthy)
        .unwrap_or(false);
    payload.insert("create".to_string(), Value::Bool(create));
    core.call("layout.set", &Value::Object(payload))
        .map_err(|error| {
            CommandError::new(
                409,
                format!("EmuLibrary could not save the layout: {}", error.message),
            )
        })
}

pub(crate) fn emulation_core(
    native: &NativeService,
    config: &ConfigStore,
) -> Result<std::sync::Arc<crate::native::emulibrary::EmuLibrary>, CommandError> {
    if !emulation_enabled(config) {
        return Err(emulation_off());
    }
    native
        .emulibrary()
        .map_err(|error| CommandError::new(409, error.message))
}

fn deeplink_truthy(value: &Value) -> bool {
    match value {
        Value::Null => false,
        Value::Bool(flag) => *flag,
        Value::Number(number) => number.as_f64().map(|n| n != 0.0).unwrap_or(false),
        Value::String(text) => !text.is_empty(),
        Value::Array(items) => !items.is_empty(),
        Value::Object(map) => !map.is_empty(),
    }
}

fn deeplink_text(data: Option<&Map<String, Value>>, key: &str) -> String {
    data.and_then(|map| map.get(key))
        .filter(|value| deeplink_truthy(value))
        .map(crate::domain::config::py_string)
        .unwrap_or_default()
}

fn deeplink_rom(value: &Value) -> Option<i64> {
    match value {
        Value::Number(number) => number
            .as_i64()
            .or_else(|| number.as_f64().map(|float| float as i64)),
        Value::String(text) => text.trim().parse::<i64>().ok(),
        Value::Bool(flag) => Some(i64::from(*flag)),
        _ => None,
    }
}

/// `GET /api/deeplink`: take the pending deep-link target, once.
pub fn deeplink_take_payload(core: &CoreState) -> Value {
    let target = core
        .deeplinks
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
        .take();
    json!({"target": target})
}

/// Queue a target and switch servers when the link names one; a link opened
/// from another server lands on that server's game.
pub fn deeplink_accept(core: &CoreState, target: Value) -> Value {
    let server = target
        .get("server")
        .filter(|value| deeplink_truthy(value))
        .map(crate::domain::config::py_string)
        .unwrap_or_default();
    if !server.is_empty() && core.status.config().activate_server(&server).is_ok() {
        *core
            .notes
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner()) = NotesState::default();
    }
    *core
        .deeplinks
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner()) = Some(target.clone());
    json!({"target": target})
}

/// `POST /api/deeplink`: a `{url}` link or a `{rom, platform, name, play,
/// server}` body, stored as the pending target.
pub fn deeplink_push_payload(core: &CoreState, body: &Value) -> Result<Value, CommandError> {
    let data = body.as_object();
    let url = data
        .and_then(|map| map.get("url"))
        .filter(|value| deeplink_truthy(value));
    let target = if let Some(raw) = url {
        crate::domain::deeplink::parse_deeplink(&crate::domain::config::py_string(raw))
            .map_err(|message| CommandError::new(400, message))?
    } else if let Some(raw_rom) = data
        .and_then(|map| map.get("rom"))
        .filter(|value| deeplink_truthy(value))
    {
        let rom = deeplink_rom(raw_rom)
            .ok_or_else(|| CommandError::new(400, "The link has a ROM id that is not a number."))?;
        json!({
            "rom": rom,
            "platform": deeplink_text(data, "platform"),
            "name": deeplink_text(data, "name"),
            "play": data.and_then(|map| map.get("play")).map(deeplink_truthy).unwrap_or(false),
            "server": deeplink_text(data, "server"),
            "at": crate::domain::deeplink::local_stamp(),
        })
    } else {
        return Err(CommandError::new(400, "A RomMArcade URL is required."));
    };
    Ok(deeplink_accept(core, target))
}

/// `GET /api/debug`: identity, the masked config and the paths the service
/// uses.  The Tauri build has no Python, so `python` is null.
pub fn debug_payload(status: &StatusService) -> Value {
    let version = env!("ROMMARCADE_VERSION");
    json!({
        "product": crate::domain::romm::PRODUCT,
        "version": version,
        "user_agent": crate::domain::romm::USER_AGENT,
        "config": status.config().masked(),
        "python": Value::Null,
        "pid": std::process::id(),
        "data_dir": crate::domain::paths::data_dir().to_string_lossy(),
        "config_dir": crate::domain::paths::config_dir().to_string_lossy(),
    })
}

/// `GET /api/displays`: enabled displays plus the configured launch display.
pub fn displays_payload(status: &StatusService) -> Value {
    let mut result = crate::domain::displays::list_displays();
    let config_value = status.config().get();
    let current = config_value
        .get("launch")
        .and_then(|launch| launch.get("display"))
        .map(crate::domain::config::py_string)
        .unwrap_or_default();
    result["current"] = json!(current);
    result
}

/// `GET /api/controllers`: controller hardware and the active profile.
/// Python caches the probe for two seconds; probing on every read is the same
/// answer without the stale window, and `fresh` therefore changes nothing.
pub fn controllers_payload(status: &StatusService, _fresh: bool) -> Value {
    let config_value = status.config().get();
    let section = config_value
        .get("controller")
        .cloned()
        .unwrap_or_else(|| json!({}));
    let override_value = section
        .get("profile")
        .filter(|value| crate::domain::config::truthy(value))
        .cloned()
        .unwrap_or_else(|| json!("auto"));
    let start_exits_game = section
        .get("start_exits_game")
        .map(crate::domain::config::truthy)
        .unwrap_or_else(crate::domain::config::start_exits_game);
    let rows = crate::domain::controllers::detect_controllers();
    crate::domain::controllers::status(&override_value, start_exits_game, &rows)
}

/// `GET /api/emulation/emulators`: the native emulator inventory, optionally
/// narrowed to one platform.
pub fn emulation_emulators_from(
    native: &NativeService,
    config: &ConfigStore,
    platform: &str,
) -> Result<Value, CommandError> {
    let core = emulation_core(native, config)?;
    core.call("emulators", &json!({"platform": platform}))
        .map_err(|error| {
            CommandError::new(
                502,
                format!("EmuLibrary could not scan emulators: {}", error.message),
            )
        })
}

/// `GET /api/emulation/bios`: grouped BIOS/system-file status for a platform.
pub fn emulation_bios_from(
    native: &NativeService,
    config: &ConfigStore,
    platform: &str,
    emulator: &str,
) -> Result<Value, CommandError> {
    if platform.trim().is_empty() {
        return Err(CommandError::new(400, "A platform is required."));
    }
    let core = emulation_core(native, config)?;
    let mut chosen = emulator.trim().to_string();
    if chosen.is_empty() {
        chosen = emulator_choice(config, native, platform);
    }
    let mut payload = json!({"platform": platform});
    if !chosen.is_empty() {
        payload["emulator"] = json!(chosen);
    }
    match core.call("bios", &payload) {
        Ok(mut value) => {
            if let Some(groups) = value.get_mut("groups").and_then(Value::as_array_mut) {
                for group in groups {
                    if let Some(files) = group.get_mut("files").and_then(Value::as_array_mut) {
                        add_bios_regions(native, platform, files);
                    }
                }
            }
            Ok(value)
        }
        Err(error) if error.code.as_deref() == Some("PLATFORM_NOT_FOUND") => Ok(json!({
            "platform": platform,
            "platform_known": false,
            "ready": false,
            "groups": [],
        })),
        Err(error) => Err(CommandError::new(
            502,
            format!("EmuLibrary could not scan BIOS files: {}", error.message),
        )),
    }
}

/// `GET /api/emulation/saves`: this computer's save artifacts for a platform.
pub fn emulation_saves_from(
    native: &NativeService,
    config: &ConfigStore,
    platform: &str,
    emulator: &str,
    checksum: bool,
    include_missing: bool,
) -> Result<Value, CommandError> {
    if platform.trim().is_empty() {
        return Err(CommandError::new(400, "A platform is required."));
    }
    let core = emulation_core(native, config)?;
    let mut payload = json!({"platform": platform});
    if !emulator.trim().is_empty() {
        payload["emulator"] = json!(emulator.trim());
    }
    if checksum {
        payload["checksum"] = json!(true);
    }
    if include_missing {
        payload["include_missing"] = json!(true);
    }
    match core.call("saves", &payload) {
        Ok(value) => Ok(value),
        Err(error) if error.code.as_deref() == Some("PLATFORM_NOT_FOUND") => Ok(json!({
            "platform": platform,
            "platform_known": false,
            "count": 0,
            "saves": [],
        })),
        Err(error) => Err(CommandError::new(
            502,
            format!("EmuLibrary could not scan saves: {}", error.message),
        )),
    }
}

/// `GET /api/emulation/configs`: named built-in/approved configs, filtered by
/// emulator, platform, device and free-text `q`, sorted by name and capped by
/// `limit` (1..200, default 50) the way Python's config store lists them.
pub fn emulation_configs_from(
    native: &NativeService,
    config: &ConfigStore,
    args: &Value,
) -> Result<Value, CommandError> {
    let core = emulation_core(native, config)?;
    let text = |key: &str| {
        args.get(key)
            .and_then(Value::as_str)
            .unwrap_or("")
            .trim()
            .to_string()
    };
    let emulator = text("emulator");
    let platform = text("platform");
    let device = text("device");
    let query = text("q").to_lowercase();
    let limit = args
        .get("limit")
        .and_then(|value| {
            value
                .as_i64()
                .or_else(|| value.as_str().and_then(|text| text.trim().parse().ok()))
        })
        .map(|value| value.clamp(1, 200))
        .unwrap_or(50);
    let mut payload = json!({});
    if !emulator.is_empty() {
        payload["emulator"] = json!(emulator);
    }
    if !platform.is_empty() {
        payload["platform"] = json!(platform);
    }
    let data = core.call("configs", &payload).map_err(|error| {
        CommandError::new(
            502,
            format!("EmuLibrary could not list configs: {}", error.message),
        )
    })?;
    let mut items: Vec<Value> = data
        .get("items")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    items.retain(|item| {
        let device_ok = device.is_empty() || or_empty(item.get("device")) == device;
        let query_ok = if query.is_empty() {
            true
        } else {
            let mut hay = String::new();
            for key in ["name", "slug", "description", "author", "emulator"] {
                hay.push_str(&or_empty(item.get(key)).to_lowercase());
                hay.push(' ');
            }
            if let Some(tags) = item.get("tags").and_then(Value::as_array) {
                for tag in tags {
                    hay.push_str(&or_empty(Some(tag)).to_lowercase());
                    hay.push(' ');
                }
            }
            hay.contains(&query)
        };
        device_ok && query_ok
    });
    items.sort_by(|left, right| {
        let key = |item: &Value| {
            (
                or_empty(item.get("name")).to_lowercase(),
                or_empty(item.get("slug")),
            )
        };
        key(left).cmp(&key(right))
    });
    let total = items.len();
    items.truncate(limit as usize);
    Ok(json!({
        "configs": items.clone(),
        "items": items,
        "total": total,
        "limit": limit,
        "offset": 0,
    }))
}

// -- library-backed reads ----------------------------------------------------

const IGDB_TTL: Duration = Duration::from_secs(600);

pub(crate) fn visibility_sets(
    config: &ConfigStore,
) -> (
    std::collections::HashSet<String>,
    std::collections::HashSet<String>,
) {
    let cfg = config.get();
    let hidden: std::collections::HashSet<String> = cfg
        .get("platforms")
        .and_then(|platforms| platforms.get("hidden"))
        .and_then(Value::as_array)
        .map(|items| {
            items
                .iter()
                .map(|item| crate::domain::config::py_string(item).to_lowercase())
                .collect()
        })
        .unwrap_or_default();
    let lock = cfg.get("lock");
    let enabled = lock
        .and_then(|section| section.get("enabled"))
        .map(crate::domain::config::truthy)
        .unwrap_or(false);
    let allow: std::collections::HashSet<String> = if enabled {
        lock.and_then(|section| section.get("platforms"))
            .and_then(Value::as_array)
            .map(|items| {
                items
                    .iter()
                    .map(|item| crate::domain::config::py_string(item).to_lowercase())
                    .collect()
            })
            .unwrap_or_default()
    } else {
        std::collections::HashSet::new()
    };
    (hidden, allow)
}

pub(crate) fn library_items(core: &CoreState) -> Result<Arc<Vec<Value>>, CommandError> {
    super::shelf::library(core).map(|library| library.items)
}

const SIMILAR_TTL: Duration = Duration::from_secs(300);

/// `_playable_similar`: the shelf entry a similarity row can open, following
/// a version group.  A row that is itself on the shelf answers as-is;
/// otherwise its linked siblings whose title normalises the same are the
/// candidates, and the shelf's preferred one wins.
pub fn playable_similar(rom: &Value, games: &HashMap<i64, Value>) -> Option<Value> {
    let ident = int_of(rom.get("id"));
    if let Some(entry) = games.get(&ident) {
        return Some(entry.clone());
    }
    let name = crate::domain::library::rom_name_key(rom);
    let mut siblings: Vec<&Value> = Vec::new();
    if let Some(items) = rom.get("sibling_roms").and_then(Value::as_array) {
        for sibling in items {
            let id = int_of(sibling.get("id"));
            if let Some(entry) = games.get(&id) {
                if crate::domain::library::rom_name_key(entry) == name {
                    siblings.push(entry);
                }
            }
        }
    }
    siblings
        .into_iter()
        .min_by_key(|entry| crate::domain::library::rom_preference(entry))
        .cloned()
}

fn rounded_score(value: Option<&Value>) -> f64 {
    let number = match value {
        Some(Value::Number(number)) => number.as_f64().unwrap_or(0.0),
        Some(Value::String(text)) => text.trim().parse::<f64>().unwrap_or(0.0),
        Some(Value::Bool(true)) => 1.0,
        _ => 0.0,
    };
    if !number.is_finite() {
        return 0.0;
    }
    (number * 10000.0).round() / 10000.0
}

/// Shape one `GET /api/roms/{id}/similar` answer: resolve each row onto the
/// playable shelf entry, drop unresolvable ones, dedupe and keep RomM's order.
pub fn similar_payload(rom_id: i64, rows: &[Value], library: &[Value]) -> Value {
    let games: HashMap<i64, Value> = library
        .iter()
        .filter_map(|entry| {
            let id = entry.get("id").filter(|value| !value.is_null())?;
            Some((int_of(Some(id)), entry.clone()))
        })
        .collect();
    let mut items: Vec<Value> = Vec::new();
    let mut seen: std::collections::HashSet<i64> = std::collections::HashSet::new();
    for row in rows {
        let Some(rom) = row.get("rom").filter(|value| value.is_object()) else {
            continue;
        };
        if !value_truthy(rom.get("id")) {
            continue;
        }
        let game = if games.is_empty() {
            Some(rom.clone())
        } else {
            playable_similar(rom, &games)
        };
        let Some(game) = game else {
            continue;
        };
        let has_id = game
            .get("id")
            .map(|value| value_truthy(Some(value)))
            .unwrap_or(false);
        if !has_id {
            continue;
        }
        let ident = int_of(game.get("id"));
        if !seen.insert(ident) {
            continue;
        }
        let name = {
            let value = or_empty(game.get("name"));
            if value.is_empty() {
                or_empty(game.get("fs_name"))
            } else {
                value
            }
        };
        let platform_name = {
            let value = or_empty(game.get("platform_display_name"));
            if value.is_empty() {
                or_empty(game.get("platform_slug"))
            } else {
                value
            }
        };
        let reasons: Vec<Value> = row
            .get("reasons")
            .and_then(Value::as_array)
            .map(|list| {
                list.iter()
                    .filter(|reason| reason.is_object())
                    .map(|reason| {
                        json!({
                            "facet": or_empty(reason.get("facet")),
                            "value": or_empty(reason.get("value")),
                        })
                    })
                    .collect()
            })
            .unwrap_or_default();
        items.push(json!({
            "id": ident,
            "name": name,
            "platform_name": platform_name,
            "platform_slug": or_empty(game.get("platform_slug")),
            "cover": value_truthy(game.get("path_cover_large"))
                || value_truthy(game.get("url_cover")),
            "score": rounded_score(row.get("score")),
            "reasons": reasons,
        }));
    }
    json!({"rom_id": rom_id, "items": items, "unsupported": false})
}

/// `GET /api/roms/{id}/similar` (route flag `fresh`): RomM's similarity index
/// resolved onto this library's shelf, cached for five minutes.  A build
/// without the index answers `unsupported: true` instead of an error.
pub fn similar_roms_from(
    core: &CoreState,
    rom_id: i64,
    fresh: bool,
) -> Result<Value, CommandError> {
    let config = core.status.config();
    let server_id = active_server_id(config);
    let key = format!("similar:{server_id}:{rom_id}");
    if !fresh {
        let state = core
            .notes
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        if let Some((at, value)) = state.achievements.get(&key) {
            if at.elapsed() < SIMILAR_TTL {
                return Ok(value.clone());
            }
        }
    }
    let client = active_client(config)?;
    let payload = match client.similar_roms(rom_id, 12) {
        Ok(rows) => {
            let library = library_items(core)?;
            similar_payload(rom_id, &rows, &library)
        }
        Err(error) if error.status == 404 || error.status == 405 => {
            json!({"rom_id": rom_id, "items": [], "unsupported": true})
        }
        Err(error) => return Err(CommandError::from_romm(error)),
    };
    core.notes
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
        .achievements
        .insert(key, (Instant::now(), payload.clone()));
    Ok(payload)
}

fn music_502(error: RomMError) -> CommandError {
    CommandError::new(502, error.message)
}

fn music_duration(value: Option<&Value>) -> f64 {
    match value {
        None | Some(Value::Null) => 0.0,
        Some(Value::Bool(flag)) => {
            if *flag {
                1.0
            } else {
                0.0
            }
        }
        Some(Value::Number(number)) => number.as_f64().unwrap_or(0.0),
        Some(Value::String(text)) => text.trim().parse::<f64>().unwrap_or(0.0),
        _ => 0.0,
    }
}

/// `GET /api/music`: totals, the album cards and the playlists in one answer.
pub fn music_home_from(core: &CoreState, _fresh: bool) -> Result<Value, CommandError> {
    let client = active_client(core.status.config())?;
    let mut stats = json!({});
    let mut games = json!({"items": [], "total": 0});
    let mut playlists: Vec<Value> = Vec::new();
    let mut errors: Vec<String> = Vec::new();
    match client.music_stats() {
        Ok(value) => stats = value,
        Err(error) => errors.push(error.message),
    }
    let games_params = [
        ("limit".to_string(), "60".to_string()),
        ("order_by".to_string(), "value".to_string()),
    ];
    match client.music_facet("games", &games_params) {
        Ok(value) => games = crate::domain::music::game_page(&value),
        Err(error) => errors.push(error.message),
    }
    match client.music_playlists() {
        Ok(rows) => {
            playlists = rows.iter().map(crate::domain::music::playlist).collect();
        }
        Err(error) => errors.push(error.message),
    }
    let stats_present = crate::domain::config::truthy(&stats);
    let error_text = if !errors.is_empty() && !stats_present {
        errors[0].clone()
    } else {
        String::new()
    };
    let duration = music_duration(stats.get("total_duration_seconds"));
    let game_items = games.get("items").cloned().unwrap_or_else(|| json!([]));
    Ok(json!({
        "tracks": int_of(stats.get("total_tracks")),
        "duration": duration,
        "games": game_items,
        "games_total": int_of(games.get("total")),
        "playlists": playlists,
        "error": error_text,
    }))
}

/// `GET /api/music/games`: the games that have soundtrack tracks.
pub fn music_games_from(core: &CoreState, params: &Value) -> Result<Value, CommandError> {
    let client = active_client(core.status.config())?;
    let query = crate::domain::music::music_params(params);
    let data = client.music_facet("games", &query).map_err(music_502)?;
    Ok(crate::domain::music::game_page(&data))
}

/// `GET /api/music/facets/{kind}`: albums, artists, genres, years, platforms or
/// game-genres.
pub fn music_facets_from(
    core: &CoreState,
    kind: &str,
    params: &Value,
) -> Result<Value, CommandError> {
    let kind = kind.trim().to_lowercase();
    if !matches!(
        kind.as_str(),
        "albums" | "artists" | "genres" | "years" | "platforms" | "game-genres"
    ) {
        return Err(CommandError::new(404, "No such jukebox list."));
    }
    let client = active_client(core.status.config())?;
    let query = crate::domain::music::music_params(params);
    let data = client.music_facet(&kind, &query).map_err(music_502)?;
    if kind == "platforms" {
        let rows: Vec<Value> = match &data {
            Value::Object(map) => map
                .get("items")
                .and_then(Value::as_array)
                .cloned()
                .unwrap_or_default(),
            Value::Array(items) => items.clone(),
            _ => Vec::new(),
        };
        let items: Vec<Value> = rows
            .iter()
            .filter(|row| row.is_object())
            .map(crate::domain::music::platform_facet)
            .collect();
        let count = items.len();
        return Ok(json!({
            "items": items,
            "total": count,
            "limit": count,
            "offset": 0,
        }));
    }
    Ok(crate::domain::music::facet_page(&data))
}

/// `GET /api/music/playlists`: the playlist list.
pub fn music_playlists_from(core: &CoreState) -> Result<Value, CommandError> {
    let client = active_client(core.status.config())?;
    let rows = client.music_playlists().map_err(music_502)?;
    let items: Vec<Value> = rows.iter().map(crate::domain::music::playlist).collect();
    Ok(json!({"items": items}))
}

/// `POST /api/music/favorite`: star or unstar one or more tracks.
pub fn set_music_favorite_from(core: &CoreState, body: &Value) -> Result<Value, CommandError> {
    let data = body.as_object();
    let mut ids: Vec<i64> = Vec::new();
    if let Some(values) = data
        .and_then(|map| map.get("rom_file_ids"))
        .and_then(Value::as_array)
    {
        for value in values {
            let ident = int_of(Some(value));
            if ident > 0 {
                ids.push(ident);
            }
        }
    }
    if ids.is_empty() {
        return Err(CommandError::new(400, "Send the track ids to star."));
    }
    let favorite = data
        .and_then(|map| map.get("favorite"))
        .map(crate::domain::config::truthy)
        .unwrap_or(true);
    let client = active_client(core.status.config())?;
    match client.set_music_favorite(&ids, favorite) {
        Ok(_) => Ok(json!({"ok": true, "rom_file_ids": ids, "favorite": favorite})),
        Err(error) if error.status == 403 => Err(CommandError::new(
            400,
            "RomM refused the star: this client token needs the roms.user.write scope.",
        )),
        Err(error) => Err(CommandError::new(502, error.message)),
    }
}

const FIRMWARE_UPLOAD_LIMIT: usize = 2 * 1024 * 1024 * 1024;
const FIRMWARE_DECODE_STEP: usize = 4 * 1024 * 1024;

pub(crate) fn firmware_action_error(action: &str, error: RomMError) -> CommandError {
    if error.status == 403 {
        return CommandError::new(
            400,
            format!(
                "RomM refused the {action}: this client token needs the firmware.write scope. Re-pair the server or create a token with firmware.write in RomM."
            ),
        );
    }
    CommandError::from_romm(error)
}

fn firmware_rows(platform_row: &Value, items: Vec<Value>, bios_root: &str) -> Vec<Value> {
    let fs_slug = or_empty(platform_row.get("fs_slug"));
    let platform_slug = if fs_slug.is_empty() {
        or_empty(platform_row.get("slug"))
    } else {
        fs_slug
    };
    let mut out: Vec<Value> = Vec::new();
    for item in items {
        let Some(map) = item.as_object() else {
            continue;
        };
        let target = if bios_root.is_empty() {
            String::new()
        } else {
            crate::domain::naming::bios_target(&item, bios_root)
        };
        let installed = !target.is_empty() && std::path::Path::new(&target).exists();
        let mut row = map.clone();
        row.insert("target".to_string(), json!(target));
        row.insert("installed".to_string(), json!(installed));
        row.insert("platform".to_string(), json!(platform_slug));
        out.push(Value::Object(row));
    }
    out
}

pub(crate) fn emulation_bios_root(native: &NativeService) -> String {
    native
        .emulibrary()
        .ok()
        .and_then(|core| core.call("layout", &json!({})).ok())
        .and_then(|layout| {
            layout
                .get("bios_root")
                .and_then(Value::as_str)
                .map(str::to_string)
        })
        .unwrap_or_default()
}

pub(crate) fn resolve_platform_row(
    client: &RomMClient,
    key: &str,
) -> Result<Option<Value>, CommandError> {
    let wanted = key.to_string();
    let wanted_lower = key.to_lowercase();
    let rows = client.platforms().map_err(CommandError::from_romm)?;
    for row in rows {
        let id = or_empty(row.get("id"));
        let slug = or_empty(row.get("slug")).to_lowercase();
        let fs_slug = or_empty(row.get("fs_slug")).to_lowercase();
        if (!id.is_empty() && id == wanted)
            || (!slug.is_empty() && slug == wanted_lower)
            || (!fs_slug.is_empty() && fs_slug == wanted_lower)
        {
            return Ok(Some(row));
        }
    }
    Ok(None)
}

/// `firmware(platform_id)`: RomM's firmware rows with the local target path,
/// whether that file exists, and the platform's folder slug.
pub(crate) fn firmware_list(
    core: &CoreState,
    client: &RomMClient,
    platform_id: i64,
) -> Result<Vec<Value>, CommandError> {
    let key = platform_id.to_string();
    let platform_row = resolve_platform_row(client, &key)?
        .unwrap_or_else(|| json!({"id": platform_id, "fs_slug": "", "name": ""}));
    let items = client.firmware(platform_id).unwrap_or_default();
    let bios_root = emulation_bios_root(&core.native);
    let mut rows = firmware_rows(&platform_row, items, &bios_root);
    for row in &mut rows {
        let Some(entry) = row.as_object_mut() else {
            continue;
        };
        let slug = entry
            .get("platform")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string();
        let name = entry
            .get("file_name")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string();
        if let Some(region) = core.native.bios_region(&slug, &name) {
            entry.insert("region".into(), json!(region));
        }
    }
    Ok(rows)
}

/// `GET /api/firmware/{id}`: firmware files RomM holds for one platform.
pub fn firmware_from(core: &CoreState, platform_id: i64) -> Result<Value, CommandError> {
    let client = active_client(core.status.config())?;
    let rows = firmware_list(core, &client, platform_id)?;
    Ok(json!({"firmware": rows}))
}

/// `POST /api/firmware/{id}/delete`: drop one firmware file from RomM.
pub fn delete_firmware_from(core: &CoreState, firmware_id: i64) -> Result<Value, CommandError> {
    let client = active_client(core.status.config())?;
    client
        .delete_firmware(firmware_id)
        .map_err(|error| firmware_action_error("delete", error))?;
    Ok(json!({"deleted": firmware_id}))
}

/// `POST /api/firmware/upload`: spool the base64 body (up to 2 GB) to disk and
/// stream it to RomM as one multipart part, then return the refreshed list.
pub fn upload_firmware_from(core: &CoreState, body: &Value) -> Result<Value, CommandError> {
    let platform_id = int_of(body.get("platform_id"));
    let file_name = body
        .get("file_name")
        .filter(|value| value_truthy(Some(value)))
        .map(crate::domain::config::py_string)
        .unwrap_or_default()
        .trim()
        .to_string();
    let encoded = body
        .get("content")
        .filter(|value| value_truthy(Some(value)))
        .map(crate::domain::config::py_string)
        .unwrap_or_default();
    if platform_id <= 0 || file_name.is_empty() || encoded.is_empty() {
        return Err(CommandError::new(
            400,
            "Choose a BIOS file and a platform to upload it to.",
        ));
    }
    let spool = std::env::temp_dir().join(format!(
        "rommarcade-firmware-{}.upload",
        uuid::Uuid::new_v4().simple()
    ));
    let result = (|| -> Result<Value, CommandError> {
        {
            use std::io::Write;
            let mut handle = std::fs::File::create(&spool).map_err(|error| {
                CommandError::new(
                    500,
                    format!("The BIOS file could not be stored for upload: {error}"),
                )
            })?;
            let mut written: usize = 0;
            for chunk in encoded.as_bytes().chunks(FIRMWARE_DECODE_STEP) {
                let text = std::str::from_utf8(chunk)
                    .map_err(|_| CommandError::new(400, "The BIOS file could not be decoded."))?;
                let Some(decoded) = decode_base64_strict(text) else {
                    return Err(CommandError::new(
                        400,
                        "The BIOS file could not be decoded.",
                    ));
                };
                written += decoded.len();
                if written > FIRMWARE_UPLOAD_LIMIT {
                    return Err(CommandError::new(
                        400,
                        "That BIOS file is larger than 2 GB.",
                    ));
                }
                handle.write_all(&decoded).map_err(|error| {
                    CommandError::new(
                        500,
                        format!("The BIOS file could not be stored for upload: {error}"),
                    )
                })?;
            }
            if written == 0 {
                return Err(CommandError::new(400, "The BIOS file is empty."));
            }
        }
        let size = std::fs::metadata(&spool)
            .map_err(|_| CommandError::new(400, "That BIOS file could not be read."))?
            .len();
        if size == 0 {
            return Err(CommandError::new(400, "That BIOS file is empty."));
        }
        if size > FIRMWARE_UPLOAD_LIMIT as u64 {
            return Err(CommandError::new(
                400,
                "That BIOS file is larger than 2 GB.",
            ));
        }
        let client = active_client(core.status.config())?;
        let uploaded = client
            .upload_firmware_file(platform_id, &file_name, &spool)
            .map_err(|error| firmware_action_error("upload", error))?;
        let firmware = firmware_list(core, &client, platform_id)?;
        Ok(json!({"uploaded": uploaded, "firmware": firmware}))
    })();
    let _ = std::fs::remove_file(&spool);
    result
}

const MEDIA_DOC_LIMIT: usize = 64 * 1024 * 1024;
const MEDIA_SCREENSHOT_LIMIT: usize = 24 * 1024 * 1024;

fn media_action_error(action: &str, scope: &str, error: RomMError) -> CommandError {
    if error.status == 403 {
        return CommandError::new(
            400,
            format!(
                "RomM refused the {action}: this client token needs the {scope} scope. Re-pair the server or create a token with {scope} in RomM."
            ),
        );
    }
    CommandError::from_romm(error)
}

/// `_upload_body`: a base64 media upload with its name, size and cap checked.
pub(super) fn media_upload_body(
    body: &Value,
    limit: usize,
    noun: &str,
) -> Result<(String, Vec<u8>), CommandError> {
    let data = body.as_object();
    let text = |key: &str| -> String {
        data.and_then(|map| map.get(key))
            .filter(|value| value_truthy(Some(value)))
            .map(crate::domain::config::py_string)
            .unwrap_or_default()
    };
    let file_name = text("file_name").trim().to_string();
    let encoded = text("content");
    if file_name.is_empty() || encoded.is_empty() {
        return Err(CommandError::new(
            400,
            format!("Choose a {noun} file to upload."),
        ));
    }
    if file_name.contains('/') || file_name.contains('\\') || file_name == "." || file_name == ".."
    {
        return Err(CommandError::new(
            400,
            "That file name cannot be stored on the server.",
        ));
    }
    let Some(content) = decode_base64_strict(&encoded) else {
        return Err(CommandError::new(
            400,
            format!("The {noun} file could not be decoded."),
        ));
    };
    if content.is_empty() {
        return Err(CommandError::new(400, format!("The {noun} file is empty.")));
    }
    if content.len() > limit {
        return Err(CommandError::new(
            400,
            format!(
                "That {noun} file is larger than {} MB.",
                limit / (1024 * 1024)
            ),
        ));
    }
    Ok((file_name, content))
}

/// `_media_refresh`: run one media write, then answer with the repainted
/// media section (and `{}` for a write that returned nothing).
fn media_refresh(
    core: &CoreState,
    rom_id: i64,
    result: Option<Value>,
) -> Result<Value, CommandError> {
    let refreshed = rom_media_from(core, rom_id, true)?;
    let media = refreshed.get("media").cloned().unwrap_or_else(|| json!({}));
    let result = result
        .filter(|value| value_truthy(Some(value)))
        .unwrap_or_else(|| json!({}));
    Ok(json!({"ok": true, "result": result, "media": media}))
}

/// `POST /api/roms/{id}/media/(manual|walkthrough)/upload`.
pub fn upload_rom_doc_from(
    core: &CoreState,
    rom_id: i64,
    category: &str,
    body: &Value,
) -> Result<Value, CommandError> {
    if category != "manual" && category != "walkthrough" {
        return Err(CommandError::new(400, "Unknown media category."));
    }
    let noun = if category == "manual" {
        "manual"
    } else {
        "walkthrough"
    };
    let (file_name, content) = media_upload_body(body, MEDIA_DOC_LIMIT, noun)?;
    let client = active_client(core.status.config())?;
    let result = client
        .upload_rom_doc(rom_id, category, &file_name, &content)
        .map_err(|error| media_action_error(&format!("{noun} upload"), "roms.write", error))?;
    media_refresh(core, rom_id, Some(result))
}

/// `POST /api/roms/{id}/media/walkthrough/gamefaqs`.
pub fn add_gamefaqs_walkthrough_from(
    core: &CoreState,
    rom_id: i64,
    body: &Value,
) -> Result<Value, CommandError> {
    let url = body
        .get("url")
        .filter(|value| value_truthy(Some(value)))
        .map(crate::domain::config::py_string)
        .unwrap_or_default()
        .trim()
        .to_string();
    if !url
        .to_lowercase()
        .starts_with("https://gamefaqs.gamespot.com/")
    {
        return Err(CommandError::new(
            400,
            "Paste an https://gamefaqs.gamespot.com guide URL.",
        ));
    }
    let client = active_client(core.status.config())?;
    let result = client
        .add_gamefaqs_walkthrough(rom_id, &url)
        .map_err(|error| media_action_error("GameFAQs fetch", "roms.write", error))?;
    media_refresh(core, rom_id, Some(result))
}

/// `POST /api/roms/{id}/media/doc/delete`.
pub fn delete_rom_doc_from(
    core: &CoreState,
    rom_id: i64,
    body: &Value,
) -> Result<Value, CommandError> {
    let category = body
        .get("category")
        .filter(|value| value_truthy(Some(value)))
        .map(crate::domain::config::py_string)
        .unwrap_or_default();
    if category != "manual" && category != "walkthrough" {
        return Err(CommandError::new(
            400,
            "Say whether the file is a manual or a walkthrough.",
        ));
    }
    let file_id = int_of(body.get("file_id"));
    if file_id <= 0 {
        return Err(CommandError::new(400, "A file id is required."));
    }
    let client = active_client(core.status.config())?;
    let result = client
        .delete_rom_doc(rom_id, &category, file_id)
        .map_err(|error| media_action_error("document delete", "roms.write", error))?;
    media_refresh(core, rom_id, Some(result))
}

/// `POST /api/roms/{id}/media/manual/redownload`.
pub fn redownload_manual_from(core: &CoreState, rom_id: i64) -> Result<Value, CommandError> {
    let client = active_client(core.status.config())?;
    let result = client
        .redownload_manual(rom_id)
        .map_err(|error| media_action_error("manual download", "roms.write", error))?;
    media_refresh(core, rom_id, Some(result))
}

/// `DELETE /api/media/{id}/manual`: drop the scraped manual.
pub fn delete_scraped_manual_from(core: &CoreState, rom_id: i64) -> Result<Value, CommandError> {
    let client = active_client(core.status.config())?;
    let result = client
        .delete_manual(rom_id)
        .map_err(|error| media_action_error("manual delete", "roms.write", error))?;
    media_refresh(core, rom_id, Some(result))
}

/// `POST /api/roms/{id}/media/screenshot/upload`.
pub fn upload_rom_screenshot_from(
    core: &CoreState,
    rom_id: i64,
    body: &Value,
) -> Result<Value, CommandError> {
    let (file_name, content) = media_upload_body(body, MEDIA_SCREENSHOT_LIMIT, "screenshot")?;
    let client = active_client(core.status.config())?;
    let result = client
        .upload_screenshot(rom_id, &file_name, &content)
        .map_err(|error| media_action_error("screenshot upload", "assets.write", error))?;
    media_refresh(core, rom_id, Some(result))
}

/// `DELETE /api/roms/{id}/media/screenshot/{screenshot_id}`.
pub fn delete_rom_screenshot_from(
    core: &CoreState,
    rom_id: i64,
    screenshot_id: i64,
) -> Result<Value, CommandError> {
    let client = active_client(core.status.config())?;
    let result = client
        .delete_screenshot(screenshot_id)
        .map_err(|error| media_action_error("screenshot delete", "assets.write", error))?;
    media_refresh(core, rom_id, Some(result))
}

pub(crate) const SOUNDTRACK_LIMIT: usize = 200 * 1024 * 1024;

/// `base64.b64decode(text, validate=True)`: strict alphabet and padding.
fn decode_base64_strict(text: &str) -> Option<Vec<u8>> {
    let bytes = text.as_bytes();
    if bytes.is_empty() || !bytes.len().is_multiple_of(4) {
        return None;
    }
    let value = |byte: u8| -> Option<u8> {
        match byte {
            b'A'..=b'Z' => Some(byte - b'A'),
            b'a'..=b'z' => Some(byte - b'a' + 26),
            b'0'..=b'9' => Some(byte - b'0' + 52),
            b'+' => Some(62),
            b'/' => Some(63),
            _ => None,
        }
    };
    let chunks = bytes.len() / 4;
    let mut out: Vec<u8> = Vec::with_capacity(chunks * 3);
    for index in 0..chunks {
        let chunk = &bytes[index * 4..index * 4 + 4];
        let last = index + 1 == chunks;
        let pad = chunk.iter().filter(|byte| **byte == b'=').count();
        if pad > 2 || (pad > 0 && !last) {
            return None;
        }
        if pad == 1 && chunk[3] != b'=' {
            return None;
        }
        if pad == 2 && (chunk[2] != b'=' || chunk[3] != b'=') {
            return None;
        }
        if pad > 0 && chunk[..4 - pad].contains(&b'=') {
            return None;
        }
        let first = value(chunk[0])?;
        let second = value(chunk[1])?;
        let third = if pad >= 2 { 0 } else { value(chunk[2])? };
        let fourth = if pad >= 1 { 0 } else { value(chunk[3])? };
        out.push((first << 2) | (second >> 4));
        if pad < 2 {
            out.push((second << 4) | (third >> 2));
        }
        if pad < 1 {
            out.push((third << 6) | fourth);
        }
    }
    Some(out)
}

/// `_soundtrack_body`: the file name and bytes of an upload, validated.
pub(crate) fn soundtrack_body(body: &Value) -> Result<(String, Vec<u8>), CommandError> {
    let data = body.as_object();
    let text_field = |key: &str| -> String {
        data.and_then(|map| map.get(key))
            .filter(|value| value_truthy(Some(value)))
            .map(crate::domain::config::py_string)
            .unwrap_or_default()
    };
    let file_name = text_field("file_name").trim().to_string();
    let encoded = text_field("content");
    if file_name.is_empty() || encoded.is_empty() {
        return Err(CommandError::new(400, "Choose an audio file to upload."));
    }
    if file_name.contains('/') || file_name.contains('\\') || file_name == "." || file_name == ".."
    {
        return Err(CommandError::new(
            400,
            "That file name cannot be stored on the server.",
        ));
    }
    if !crate::domain::music::is_audio_name(&file_name) {
        return Err(CommandError::new(
            400,
            "RomM plays mp3, ogg, opus, m4a, aac, wav, flac, spc, vgm and gym.",
        ));
    }
    let Some(content) = decode_base64_strict(&encoded) else {
        return Err(CommandError::new(
            400,
            "That file did not arrive intact. Try again.",
        ));
    };
    if content.is_empty() {
        return Err(CommandError::new(400, "That file is empty."));
    }
    if content.len() > SOUNDTRACK_LIMIT {
        return Err(CommandError::new(
            400,
            "Soundtrack files are limited to 200 MB each.",
        ));
    }
    Ok((file_name, content))
}

/// `POST /api/soundtracks/inspect`: what a file says about itself before it is
/// uploaded.
pub fn inspect_soundtrack_payload(body: &Value) -> Result<Value, CommandError> {
    let (file_name, content) = soundtrack_body(body)?;
    let format = crate::domain::audiotags::format_of(&file_name);
    let tags = crate::domain::audiotags::read_tags(&file_name, &content);
    let rewritable = crate::domain::audiotags::looks_like(&file_name, &content);
    Ok(json!({
        "file_name": file_name,
        "format": format,
        "size": content.len(),
        "tags": tags,
        "rewritable": rewritable,
    }))
}

fn doc_kind(name: &str) -> &'static str {
    let (_stem, extension) = crate::domain::library::splitext(name);
    match extension.to_lowercase().as_str() {
        ".pdf" => "pdf",
        ".md" | ".markdown" => "md",
        ".txt" | ".text" | ".htm" | ".html" => "text",
        ".png" | ".jpg" | ".jpeg" | ".webp" | ".gif" => "image",
        _ => "file",
    }
}

fn basename_of(name: &str) -> &str {
    name.rsplit('/').next().unwrap_or(name)
}

/// `_is_rom_file`: whether a RomFile row is game content (not a manual, track
/// or screenshot).  A missing category reads as `game`.
pub fn is_rom_file(file: &Value) -> bool {
    let raw = or_empty(file.get("category")).to_lowercase();
    let category = if raw.is_empty() { "game" } else { raw.as_str() };
    matches!(
        category,
        "game" | "dlc" | "hack" | "mod" | "demo" | "translation" | "prototype"
    )
}

/// `_rom_media`: shape a ROM's manuals, walkthroughs and screenshots for the
/// browser.  Scraped manuals are `has_manual` + `path_manual`; uploaded ones
/// are RomFile rows whose `category` says what they are.
pub fn rom_media_payload(rom: &Value) -> Value {
    let rom_id = int_of(rom.get("id"));
    let mut manual_items: Vec<Value> = Vec::new();
    let path_manual = or_empty(rom.get("path_manual"));
    if value_truthy(rom.get("has_manual")) && !path_manual.is_empty() {
        let meta = rom
            .get("manual_metadata")
            .filter(|value| value.is_object())
            .cloned()
            .unwrap_or_else(|| json!({}));
        let base = basename_of(&path_manual).to_string();
        let title = or_empty(meta.get("title"));
        let label = if !title.is_empty() {
            title.clone()
        } else if !base.is_empty() {
            base.clone()
        } else {
            "Scraped manual".to_string()
        };
        let source = or_empty(meta.get("source"));
        manual_items.push(json!({
            "id": "scraped",
            "file_id": Value::Null,
            "file_name": base,
            "path": path_manual,
            "label": label,
            "kind": doc_kind(&path_manual),
            "size": 0,
            "scraped": true,
            "source": if source.is_empty() { "scraper".to_string() } else { source },
            "title": title,
            "author": "",
            "source_url": or_empty(rom.get("url_manual")),
            "url": format!("/api/media/{rom_id}/manual"),
        }));
    }
    let mut walkthroughs: Vec<Value> = Vec::new();
    let mut screenshot_files: Vec<Value> = Vec::new();
    if let Some(files) = rom.get("files").and_then(Value::as_array) {
        for entry in files {
            if !entry.is_object() {
                continue;
            }
            let category = or_empty(entry.get("category")).to_lowercase();
            if !matches!(category.as_str(), "manual" | "walkthrough" | "screenshot") {
                continue;
            }
            let file_id = int_of(entry.get("id"));
            if file_id <= 0 {
                continue;
            }
            let meta = entry
                .get("doc_meta")
                .filter(|value| value.is_object())
                .cloned()
                .unwrap_or_else(|| json!({}));
            let name = or_empty(entry.get("file_name"));
            let title = or_empty(meta.get("title"));
            let label = if !title.is_empty() {
                title.clone()
            } else if !name.is_empty() {
                name.clone()
            } else {
                "document".to_string()
            };
            let item = json!({
                "id": format!("file-{file_id}"),
                "file_id": file_id,
                "file_name": name,
                "label": label,
                "kind": doc_kind(&name),
                "size": int_of(entry.get("file_size_bytes")),
                "scraped": false,
                "source": or_empty(meta.get("source")),
                "title": title,
                "author": or_empty(meta.get("author")),
                "source_url": or_empty(meta.get("source_url")),
                "url": format!("/api/media/{rom_id}/doc/{file_id}"),
            });
            match category.as_str() {
                "manual" => manual_items.push(item),
                "walkthrough" => walkthroughs.push(item),
                _ => screenshot_files.push(item),
            }
        }
    }
    let mut scraped: Vec<Value> = Vec::new();
    if let Some(shots) = rom.get("merged_screenshots").and_then(Value::as_array) {
        for shot in shots {
            let path = match shot {
                Value::Object(map) => or_empty(map.get("path")),
                Value::String(text) => text.clone(),
                _ => String::new(),
            };
            if !path.starts_with("/assets/") {
                continue;
            }
            scraped.push(json!({
                "path": path,
                "url": format!(
                    "/api/media/{rom_id}/asset?path={}",
                    crate::domain::romm::quote_segment(&path)
                ),
            }));
        }
    }
    let rows: Vec<Value> = match rom.get("all_user_screenshots") {
        Some(Value::Array(items)) => items.clone(),
        _ => rom
            .get("user_screenshots")
            .and_then(Value::as_array)
            .map(|items| {
                items
                    .iter()
                    .filter(|shot| {
                        shot.is_object()
                            && shot
                                .get("is_gallery")
                                .map(|value| value_truthy(Some(value)))
                                .unwrap_or(true)
                    })
                    .cloned()
                    .collect()
            })
            .unwrap_or_default(),
    };
    let mut user: Vec<Value> = Vec::new();
    for shot in rows {
        if !shot.is_object() || !value_truthy(shot.get("id")) {
            continue;
        }
        let shot_id = int_of(shot.get("id"));
        let updated = or_empty(shot.get("updated_at"));
        user.push(json!({
            "id": shot_id,
            "file_name": or_empty(shot.get("file_name")),
            "size": int_of(shot.get("file_size_bytes")),
            "is_public": value_truthy(shot.get("is_public")),
            "user_id": shot.get("user_id").cloned().unwrap_or(Value::Null),
            "username": or_empty(shot.get("username")),
            "updated_at": updated,
            "url": format!(
                "/api/screenshot/{shot_id}?v={}",
                crate::domain::romm::quote_segment(&updated)
            ),
        }));
    }
    let supported = rom.get("has_manual").is_some()
        || rom.get("path_manual").is_some()
        || !manual_items.is_empty()
        || !walkthroughs.is_empty()
        || !scraped.is_empty()
        || !user.is_empty();
    json!({
        "supported": supported,
        "manual": {
            "items": manual_items,
            "can_redownload": value_truthy(rom.get("url_manual")),
            "scrape_url": or_empty(rom.get("url_manual")),
        },
        "walkthroughs": walkthroughs,
        "screenshots": {"scraped": scraped, "files": screenshot_files, "user": user},
    })
}

/// The ROM row a detail read works from: `GET /api/roms/{id}`, falling back
/// to the list when the single-row answer carries no files, then the same
/// game/visibility refusals as `rom_detail`.
pub(crate) fn fetch_detail_rom(
    core: &CoreState,
    client: &RomMClient,
    rom_id: i64,
) -> Result<Value, CommandError> {
    let mut rom = client.rom(rom_id).map_err(CommandError::from_romm)?;
    let has_files = rom
        .get("files")
        .and_then(Value::as_array)
        .map(|items| !items.is_empty())
        .unwrap_or(false);
    if !has_files {
        let mut query = crate::domain::romm::RomsQuery::new();
        query.limit = 1;
        query.with_files = true;
        query.rom_ids = vec![rom_id];
        let data = client.roms(&query).map_err(CommandError::from_romm)?;
        if let Some(first) = data
            .get("items")
            .and_then(Value::as_array)
            .and_then(|items| items.first())
        {
            rom = first.clone();
        }
    }
    if !crate::domain::library::is_game_rom(&rom) {
        return Err(CommandError::new(404, "That RomM entry is not a game."));
    }
    let (hidden, allow) = visibility_sets(core.status.config());
    if !crate::domain::library::rom_platform_visible(&rom, &hidden, &allow) {
        return Err(CommandError::new(404, "That game is not on this device."));
    }
    Ok(rom)
}

/// `GET /api/roms/{id}/media` (route flag `fresh`): manuals, walkthroughs and
/// screenshots for one game.  The Rust core keeps no 120 s detail cache, so
/// every call reads RomM's row; `fresh` therefore changes nothing.
pub fn rom_media_from(core: &CoreState, rom_id: i64, _fresh: bool) -> Result<Value, CommandError> {
    let client = active_client(core.status.config())?;
    let rom = fetch_detail_rom(core, &client, rom_id)?;
    Ok(json!({"media": rom_media_payload(&rom)}))
}

/// `POST /api/roms/{id}/rescan`: ask RomM for a quick scan of one game.
pub fn rescan_rom_from(core: &CoreState, rom_id: i64) -> Result<Value, CommandError> {
    let client = active_client(core.status.config())?;
    match client.scan_rom(rom_id) {
        Ok(_) => Ok(json!({"ok": true, "queued": true, "rom_id": rom_id})),
        Err(error) if error.status == 403 => Err(CommandError::new(
            400,
            "RomM refused the scan: this client token needs the tasks.run scope.",
        )),
        Err(error) => Err(CommandError::new(
            if error.status == 409 { 409 } else { 502 },
            error.message,
        )),
    }
}

fn map_removal_error(error: RomMError) -> CommandError {
    if error.status == 403 {
        CommandError::new(
            400,
            "RomM refused the removal: this client token needs the roms.write scope, and its RomM account needs permission to delete ROMs. Pair RomMArcade again, or add the scope to its token in RomM.",
        )
    } else {
        CommandError::new(if error.status == 404 { 404 } else { 502 }, error.message)
    }
}

/// `DELETE /api/roms/{id}/files/{file_id}`: remove one game file, or the whole
/// game when it was the last ROM file (RomM leaves an empty row behind).
pub fn delete_rom_file_from(
    core: &CoreState,
    rom_id: i64,
    file_id: i64,
) -> Result<Value, CommandError> {
    let client = active_client(core.status.config())?;
    let rom = fetch_detail_rom(core, &client, rom_id)?;
    let files: Vec<&Value> = rom
        .get("files")
        .and_then(Value::as_array)
        .map(|items| {
            items
                .iter()
                .filter(|row| row.get("id").map(|value| !value.is_null()).unwrap_or(false))
                .collect()
        })
        .unwrap_or_default();
    let Some(target) = files.iter().find(|row| int_of(row.get("id")) == file_id) else {
        return Err(CommandError::new(
            404,
            "That file is no longer part of this game.",
        ));
    };
    if !is_rom_file(target) {
        return Err(CommandError::new(
            400,
            "That file is not a ROM. Remove it from its own tab: Media for a manual, a walkthrough or a screenshot, Soundtrack for a track.",
        ));
    }
    let rom_file_count = files.iter().filter(|row| is_rom_file(row)).count();
    let last = rom_file_count <= 1;
    if last {
        let answer = client.delete_rom(rom_id).map_err(map_removal_error)?;
        if int_of(answer.get("successful_items")) < 1 {
            let reason = answer
                .get("errors")
                .and_then(Value::as_array)
                .map(|items| {
                    items
                        .iter()
                        .filter(|item| value_truthy(Some(item)))
                        .map(crate::domain::config::py_string)
                        .collect::<Vec<_>>()
                        .join("; ")
                })
                .unwrap_or_default();
            return Err(CommandError::new(
                409,
                if reason.is_empty() {
                    "RomM did not remove the game.".to_string()
                } else {
                    reason
                },
            ));
        }
    } else {
        client
            .delete_rom_file(rom_id, file_id)
            .map_err(map_removal_error)?;
    }
    // The shelf and the platform counts mention this file; a removed game
    // also leaves the library short an entry.
    core.shelf.forget();
    core.search.forget();
    let category = {
        let raw = or_empty(target.get("category"));
        if raw.is_empty() {
            "game".to_string()
        } else {
            raw
        }
    };
    Ok(json!({
        "ok": true,
        "removed": {
            "file_id": file_id,
            "file_name": or_empty(target.get("file_name")),
            "category": category,
        },
        "game_removed": last,
        "files_left": if last { 0 } else { files.len() - 1 },
    }))
}

/// `GET /api/genres`: genre labels and counts over the visible shelf, optionally
/// narrowed to some platforms, each by id, slug or fs_slug.
pub fn genres_from(core: &CoreState, query: &super::shelf::Query) -> Result<Value, CommandError> {
    let config = core.status.config();
    let (hidden, allow) = visibility_sets(config);
    let mut items = crate::domain::library::shelf_roms(&library_items(core)?, &hidden, &allow);
    let keys = super::shelf::platform_keys(query);
    if !keys.is_empty() {
        let platforms = super::platforms::platforms(core)?;
        super::shelf::keep_platforms(&mut items, &platforms, &keys)?;
    }
    Ok(crate::domain::library::genres_payload(&items))
}

fn game_ids(items: &[Value]) -> std::collections::HashSet<i64> {
    items
        .iter()
        .filter_map(|rom| rom.get("id").map(|value| int_of(Some(value))))
        .collect()
}

fn history_for_ids(
    core: &CoreState,
    ids: &std::collections::HashSet<i64>,
    limit: usize,
) -> Vec<Value> {
    core.state
        .history(100)
        .into_iter()
        .filter(|entry| ids.contains(&int_of(entry.get("rom_id"))))
        .take(limit)
        .collect()
}

fn platform_entry_visible(
    entry: &Value,
    hidden: &std::collections::HashSet<String>,
    allow: &std::collections::HashSet<String>,
) -> bool {
    let platform = or_empty(entry.get("platform"));
    crate::domain::library::platform_keys_visible(&[platform.as_str()], hidden, allow)
}

/// `GET /api/history`: recent plays that are still in the library.
pub fn game_history_from(core: &CoreState) -> Result<Value, CommandError> {
    let items = library_items(core)?;
    let ids = game_ids(&items);
    let history = history_for_ids(core, &ids, 30);
    Ok(json!({"history": history}))
}

/// `GET /api/installs`: installed games and recent plays still in the library,
/// filtered by platform visibility, with each install carrying its genres.
pub fn installs_payload(core: &CoreState) -> Result<Value, CommandError> {
    let items = library_items(core)?;
    let ids = game_ids(&items);
    let (hidden, allow) = visibility_sets(core.status.config());
    let mut installs: Vec<Value> = core
        .state
        .installs()
        .into_iter()
        .filter(|entry| ids.contains(&int_of(entry.get("rom_id"))))
        .filter(|entry| platform_entry_visible(entry, &hidden, &allow))
        .collect();
    let history: Vec<Value> = history_for_ids(core, &ids, 20)
        .into_iter()
        .filter(|entry| platform_entry_visible(entry, &hidden, &allow))
        .collect();
    let mut genres: HashMap<i64, Vec<String>> = HashMap::new();
    let mut platform_names: HashMap<i64, String> = HashMap::new();
    for rom in items.iter() {
        if let Some(id) = rom.get("id") {
            genres.insert(int_of(Some(id)), crate::domain::library::rom_genres(rom));
            platform_names.insert(
                int_of(Some(id)),
                crate::domain::config::py_string(rom.get("platform_name").unwrap_or(&Value::Null)),
            );
        }
    }
    for entry in installs.iter_mut() {
        let rom_id = int_of(entry.get("rom_id"));
        let found = genres.get(&rom_id).cloned().unwrap_or_default();
        if let Some(map) = entry.as_object_mut() {
            map.insert("genres".to_string(), json!(found));
            // The install's platform display name, from the library index, so
            // a readout or an aria-label can name it without a second read
            // (#267).
            let name = platform_names.get(&rom_id).cloned().unwrap_or_default();
            if !name.trim().is_empty() {
                map.insert("platform_name".to_string(), json!(name));
            }
        }
    }
    Ok(json!({"installs": installs, "history": history}))
}

/// `POST /api/installs/repair`: drop install records whose path is gone.
pub fn installs_repair_payload(core: &CoreState) -> Result<Value, CommandError> {
    let removed = core.state.repair();
    let items = library_items(core)?;
    let ids = game_ids(&items);
    let installs: Vec<Value> = core
        .state
        .installs()
        .into_iter()
        .filter(|entry| ids.contains(&int_of(entry.get("rom_id"))))
        .collect();
    Ok(json!({"removed": removed, "installs": installs}))
}

// -- favorites --------------------------------------------------------------

const FAVORITES_TTL: Duration = Duration::from_secs(40);

/// Pick the caller's favorites collection out of RomM's collection rows and
/// build the favorites payload.
pub fn favorite_selection(rows: &[Value], me: &Value, can_write: bool) -> Value {
    let favorites: Vec<&Value> = rows
        .iter()
        .filter(|row| row.is_object() && value_truthy(row.get("is_favorite")))
        .collect();
    let me_id = int_of(me.get("id"));
    let me_name = or_empty(me.get("username"));
    let mut selected: Option<&Value> = favorites.iter().copied().find(|row| {
        let owner_id = int_of(row.get("user_id"));
        let owner = {
            let username = or_empty(row.get("owner_username"));
            if username.is_empty() {
                or_empty(row.get("owner"))
            } else {
                username
            }
        };
        (me_id != 0 && owner_id == me_id) || (!me_name.is_empty() && owner == me_name)
    });
    if selected.is_none() && favorites.len() == 1 {
        selected = Some(favorites[0]);
    }
    let (id, name, count, ids) = match selected {
        Some(row) => {
            let mut ids: Vec<i64> = row
                .get("rom_ids")
                .and_then(Value::as_array)
                .map(|items| items.iter().map(|value| int_of(Some(value))).collect())
                .unwrap_or_else(Vec::new);
            ids.truncate(500);
            let listed = int_of(row.get("rom_count"));
            let count = if listed != 0 {
                listed
            } else {
                ids.len() as i64
            };
            (int_of(row.get("id")), or_empty(row.get("name")), count, ids)
        }
        None => (0, String::new(), 0, Vec::new()),
    };
    json!({
        "id": id,
        "name": name,
        "count": count,
        "ids": ids,
        "can_write": can_write,
    })
}

/// `GET /api/favorites`: the caller's Favorites collection, newly created
/// favorites included after a write.
pub fn favorites_from(core: &CoreState, fresh: bool) -> Result<Value, CommandError> {
    let config = core.status.config();
    let server_id = active_server_id(config);
    let key = format!("favorites:{server_id}");
    if !fresh {
        let state = core
            .notes
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        if let Some((at, value)) = state.achievements.get(&key) {
            if at.elapsed() < FAVORITES_TTL {
                return Ok(value.clone());
            }
        }
    }
    let client = active_client(config)?;
    let (mut rows, can_write) = match client.collections() {
        Ok(rows) => (rows, true),
        Err(error) if error.status == 403 => (Vec::new(), false),
        Err(error) => return Err(CommandError::new(502, error.message)),
    };
    if can_write {
        if let Ok(smart) = client.smart_collections() {
            rows.extend(smart);
        }
    }
    let me = cached_me(core, &client, &server_id);
    let payload = favorite_selection(&rows, &me, can_write);
    core.notes
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
        .achievements
        .insert(key, (Instant::now(), payload.clone()));
    Ok(payload)
}

fn forget_cache_key(core: &CoreState, key: &str) {
    core.notes
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
        .achievements
        .remove(key);
}

/// A collection's payload after one game moved in or out of it, so the write
/// is not followed by reading every collection again.
fn with_member(mut collection: Value, rom_id: i64, member: bool) -> Value {
    let mut ids: Vec<i64> = collection["ids"]
        .as_array()
        .map(|ids| ids.iter().map(|id| int_of(Some(id))).collect())
        .unwrap_or_default();
    let before = ids.len() as i64;
    ids.retain(|id| *id != rom_id);
    if member {
        ids.push(rom_id);
    }
    let count = int_of(collection.get("count")) + ids.len() as i64 - before;
    collection["count"] = json!(count.max(0));
    collection["ids"] = json!(ids);
    collection
}

/// The collection a write goes to: the copy we have when it names one, and
/// RomM's own answer otherwise.
fn writable_target(
    core: &CoreState,
    key: &str,
    read: fn(&CoreState, bool) -> Result<Value, CommandError>,
) -> Result<Value, CommandError> {
    match cached_payload(core, key, COLLECTIONS_CACHE_TTL) {
        Some(known) if int_of(known.get("id")) != 0 && value_truthy(known.get("can_write")) => {
            Ok(known)
        }
        _ => read(core, true),
    }
}

/// `POST /api/roms/{id}/favorite`: star or unstar a game by moving it in or out
/// of the caller's Favorites collection.
pub fn set_favorite_from(
    core: &CoreState,
    rom_id: i64,
    favorite: bool,
) -> Result<Value, CommandError> {
    let config = core.status.config();
    let server_id = active_server_id(config);
    let client = active_client(config)?;
    let current = writable_target(core, &format!("favorites:{server_id}"), favorites_from)?;
    if !value_truthy(current.get("can_write")) {
        return Err(CommandError::new(
            403,
            "This RomM token cannot change collections. Favorites need the collections.write scope: pair RomMArcade again, or use a token that has it.",
        ));
    }
    let mut collection_id = int_of(current.get("id"));
    if collection_id == 0 {
        let created = match client.create_collection("Favorites", "", false, true) {
            Ok(created) => created,
            Err(error) if error.status == 409 => {
                return Err(CommandError::new(
                    409,
                    "RomM already has a collection named Favorites that is not the favorites collection. Rename or delete it in RomM, then try again.",
                ));
            }
            Err(error) => {
                return Err(CommandError::new(
                    if error.status != 0 { error.status } else { 502 },
                    error.message,
                ));
            }
        };
        collection_id = int_of(created.get("id"));
        if collection_id == 0 {
            return Err(CommandError::new(
                502,
                "RomM did not return the new Favorites collection.",
            ));
        }
    }
    let outcome = if favorite {
        client.add_collection_roms(collection_id, &[rom_id])
    } else {
        client.remove_collection_roms(collection_id, &[rom_id])
    };
    if let Err(error) = outcome {
        // The collection may be gone from RomM: the next try looks again.
        forget_cache_key(core, &format!("favorites:{server_id}"));
        forget_cache_key(core, &format!("collections:{server_id}"));
        if error.status == 403 {
            return Err(CommandError::new(
                403,
                "RomM refused the change: this token needs collections.write.",
            ));
        }
        return Err(CommandError::new(
            if error.status != 0 { error.status } else { 502 },
            error.message,
        ));
    }
    forget_cache_key(core, &format!("collections:{server_id}"));
    let after = if int_of(current.get("id")) == collection_id {
        let after = with_member(current, rom_id, favorite);
        cache_payload(core, &format!("favorites:{server_id}"), &after);
        after
    } else {
        favorites_from(core, true)?
    };
    Ok(json!({"rom_id": rom_id, "favorite": favorite, "favorites": after}))
}

// -- collections -------------------------------------------------------------

const COLLECTIONS_CACHE_TTL: Duration = Duration::from_secs(40);
pub(crate) const VIRTUAL_KINDS: [&str; 8] = [
    "collection",
    "franchise",
    "genre",
    "mode",
    "company",
    "publisher",
    "developer",
    "all",
];
const PLAY_NEXT_NAME: &str = "Play Next";

fn cached_payload(core: &CoreState, key: &str, ttl: Duration) -> Option<Value> {
    let state = core
        .notes
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner());
    state
        .achievements
        .get(key)
        .filter(|(at, _)| at.elapsed() < ttl)
        .map(|(_, value)| value.clone())
}

fn cache_payload(core: &CoreState, key: &str, value: &Value) {
    core.notes
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
        .achievements
        .insert(key.to_string(), (Instant::now(), value.clone()));
}

/// The key `collection_art` keeps a collection's pictures under.
pub(crate) fn art_key(server: &str, kind: &str, id: &str) -> String {
    format!("{server}:{kind}:{id}")
}

/// Remember where the pictures of these rows are: a page of collections asks
/// for hundreds, and the list that names them is RomM's slowest answer.
pub(crate) fn remember_art(core: &CoreState, server: &str, kind: &str, rows: &[Value]) {
    let mut state = core.notes.lock().unwrap_or_else(|held| held.into_inner());
    for row in rows {
        let art: serde_json::Map<String, Value> = [
            "path_cover_small",
            "path_cover_large",
            "url_cover",
            "path_covers_small",
        ]
        .iter()
        .filter_map(|key| Some((key.to_string(), row.get(*key)?.clone())))
        .collect();
        state.collection_art.insert(
            art_key(server, kind, &or_empty(row.get("id"))),
            Value::Object(art),
        );
    }
}

pub(crate) fn remembered_art(core: &CoreState, key: &str) -> Option<Value> {
    let state = core.notes.lock().unwrap_or_else(|held| held.into_inner());
    state.collection_art.get(key).cloned()
}

/// `App._collection_row`: one RomM collection row in the shape the Vue pages
/// read, with this app's cover proxy paths instead of RomM's own paths.
pub fn collection_row(row: &Value, smart: bool, virtual_row: bool) -> Value {
    let id_number = int_of(row.get("id"));
    let ident_text = or_empty(row.get("id"));
    let ident = if virtual_row {
        json!(ident_text)
    } else {
        json!(id_number)
    };
    let quoted = if virtual_row {
        crate::domain::romm::quote_segment(&ident_text)
    } else {
        String::new()
    };
    let kind = if virtual_row {
        let raw = or_empty(row.get("type"));
        if raw.is_empty() {
            VIRTUAL_KINDS[0].to_string()
        } else {
            raw
        }
    } else {
        String::new()
    };
    let smart_flag = if smart { 1 } else { 0 };
    let mut covers: Vec<Value> = Vec::new();
    if let Some(paths) = row.get("path_covers_small").and_then(Value::as_array) {
        for (index, path) in paths.iter().enumerate() {
            if index >= 6 {
                break;
            }
            if !crate::domain::config::truthy(path) {
                continue;
            }
            let url = if virtual_row {
                format!("/api/collections/virtual/cover?id={quoted}&index={index}&type={kind}")
            } else {
                format!("/api/collections/{id_number}/cover/{index}?smart={smart_flag}")
            };
            covers.push(json!(url));
        }
    }
    let own_cover = if virtual_row {
        format!("/api/collections/virtual/cover?id={quoted}&type={kind}")
    } else {
        format!("/api/collections/{id_number}/cover?smart={smart_flag}")
    };
    let has_cover = ["path_cover_small", "url_cover", "path_cover_large"]
        .iter()
        .any(|key| {
            row.get(*key)
                .map(crate::domain::config::truthy)
                .unwrap_or(false)
        });
    let raw_ids: Vec<Value> = row
        .get("rom_ids")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    let listed = int_of(row.get("rom_count"));
    let count = if listed != 0 {
        listed
    } else {
        raw_ids.len() as i64
    };
    let mut rom_ids: Vec<i64> = raw_ids.iter().map(|value| int_of(Some(value))).collect();
    rom_ids.truncate(500);
    let name = or_empty(row.get("name"));
    let is_smart = smart
        || row
            .get("is_smart")
            .map(crate::domain::config::truthy)
            .unwrap_or(false);
    let is_virtual = virtual_row
        || row
            .get("is_virtual")
            .map(crate::domain::config::truthy)
            .unwrap_or(false);
    let is_play_next =
        !smart && !virtual_row && name.trim().to_lowercase() == PLAY_NEXT_NAME.to_lowercase();
    json!({
        "id": ident,
        "name": name,
        "description": or_empty(row.get("description")),
        "count": count,
        "is_favorite": row.get("is_favorite").map(crate::domain::config::truthy).unwrap_or(false),
        "is_public": row.get("is_public").map(crate::domain::config::truthy).unwrap_or(false),
        "is_smart": is_smart,
        "is_virtual": is_virtual,
        "is_play_next": is_play_next,
        "owner": or_empty(row.get("owner_username")),
        "created_at": or_empty(row.get("created_at")),
        "updated_at": or_empty(row.get("updated_at")),
        "cover": if has_cover { json!(own_cover) } else { json!("") },
        "covers": covers,
        "rom_ids": rom_ids,
        "user_id": int_of(row.get("user_id")),
    })
}

/// `GET /api/collections`: every collection this account may see, with the
/// covers RomM holds and whether the token can write them.
pub fn collections_from(core: &CoreState, fresh: bool) -> Result<Value, CommandError> {
    let config = core.status.config();
    let server_id = active_server_id(config);
    let key = format!("collections:{server_id}");
    if !fresh {
        if let Some(cached) = cached_payload(core, &key, COLLECTIONS_CACHE_TTL) {
            return Ok(cached);
        }
    }
    let client = active_client(config)?;
    let (rows, writable) = match client.collections() {
        Ok(rows) => (rows, true),
        Err(error) if error.status == 403 => (Vec::new(), false),
        Err(error) => return Err(CommandError::new(502, error.message)),
    };
    remember_art(core, &server_id, "plain", &rows);
    let mut items: Vec<Value> = rows
        .iter()
        .map(|row| collection_row(row, false, false))
        .collect();
    if writable {
        if let Ok(smart) = client.smart_collections() {
            remember_art(core, &server_id, "smart", &smart);
            items.extend(smart.iter().map(|row| collection_row(row, true, false)));
        }
    }
    let count = items.len();
    let data = json!({
        "collections": items,
        "count": count,
        "can_write": writable,
        "reason": if writable {
            ""
        } else {
            "This RomM token was paired before collections were allowed. Pair RomMArcade again (Settings → Server → Pair) to browse and edit them."
        },
    });
    cache_payload(core, &key, &data);
    Ok(data)
}

/// `GET /api/collections/{id}`: one row from the same snapshot the list serves.
pub fn collection_get_from(core: &CoreState, collection_id: i64) -> Result<Value, CommandError> {
    let snapshot = collections_from(core, false)?;
    let found = snapshot
        .get("collections")
        .and_then(Value::as_array)
        .and_then(|items| {
            items
                .iter()
                .find(|item| int_of(item.get("id")) == collection_id)
                .cloned()
        });
    match found {
        Some(item) => Ok(json!({"collection": item})),
        None => Err(CommandError::new(404, "No such collection.")),
    }
}

fn collection_write_error(error: RomMError) -> CommandError {
    CommandError::new(
        if error.status != 0 { error.status } else { 502 },
        error.message,
    )
}

/// `POST /api/collections`: create a collection and put any named roms in it.
pub fn collection_create_from(core: &CoreState, body: &Value) -> Result<Value, CommandError> {
    let payload = body.as_object().cloned().unwrap_or_default();
    let name = or_empty(payload.get("name")).trim().to_string();
    if name.is_empty() {
        return Err(CommandError::new(400, "A collection needs a name."));
    }
    let rom_ids: Vec<i64> = payload
        .get("rom_ids")
        .and_then(Value::as_array)
        .map(|items| {
            items
                .iter()
                .map(|value| int_of(Some(value)))
                .filter(|value| *value > 0)
                .collect()
        })
        .unwrap_or_default();
    let description = or_empty(payload.get("description"));
    let is_public = payload
        .get("is_public")
        .map(crate::domain::config::truthy)
        .unwrap_or(false);
    let config = core.status.config();
    let server_id = active_server_id(config);
    let client = active_client(config)?;
    let created = client
        .create_collection_with_roms(&name, &description, &rom_ids, is_public)
        .map_err(collection_write_error)?;
    forget_cache_key(core, &format!("collections:{server_id}"));
    Ok(json!({"collection": collection_row(&created, false, false)}))
}

/// `PUT /api/collections/{id}`: RomM replaces membership on update, so a body
/// that omits `rom_ids` sends the games the collection already holds.
pub fn collection_update_from(
    core: &CoreState,
    collection_id: i64,
    body: &Value,
) -> Result<Value, CommandError> {
    let payload = body.as_object().cloned().unwrap_or_default();
    let rom_ids: Option<Vec<i64>> = match payload.get("rom_ids") {
        Some(Value::Array(items)) => Some(items.iter().map(|value| int_of(Some(value))).collect()),
        _ => None,
    };
    let rom_ids = match rom_ids {
        Some(ids) => ids,
        None => {
            let snapshot = collections_from(core, false)?;
            snapshot
                .get("collections")
                .and_then(Value::as_array)
                .and_then(|items| {
                    items
                        .iter()
                        .find(|item| int_of(item.get("id")) == collection_id)
                })
                .and_then(|item| item.get("rom_ids"))
                .and_then(Value::as_array)
                .map(|ids| ids.iter().map(|value| int_of(Some(value))).collect())
                .unwrap_or_default()
        }
    };
    let name = payload
        .get("name")
        .filter(|value| !value.is_null())
        .map(crate::domain::config::py_string);
    let description = payload
        .get("description")
        .filter(|value| !value.is_null())
        .map(crate::domain::config::py_string);
    let is_public = payload
        .get("is_public")
        .filter(|value| !value.is_null())
        .map(crate::domain::config::truthy);
    let config = core.status.config();
    let server_id = active_server_id(config);
    let client = active_client(config)?;
    let updated = client
        .update_collection(
            collection_id,
            name.as_deref(),
            description.as_deref(),
            &rom_ids,
            is_public,
        )
        .map_err(collection_write_error)?;
    forget_cache_key(core, &format!("collections:{server_id}"));
    Ok(json!({"collection": collection_row(&updated, false, false)}))
}

/// `DELETE /api/collections/{id}`.
pub fn collection_delete_from(core: &CoreState, collection_id: i64) -> Result<Value, CommandError> {
    let config = core.status.config();
    let server_id = active_server_id(config);
    let client = active_client(config)?;
    client
        .delete_collection(collection_id)
        .map_err(collection_write_error)?;
    forget_cache_key(core, &format!("collections:{server_id}"));
    Ok(json!({"deleted": collection_id}))
}

/// `POST`/`DELETE /api/collections/{id}/roms`: add or remove games, then
/// answer the refetched row.
pub fn collection_membership_from(
    core: &CoreState,
    collection_id: i64,
    body: &Value,
    add: bool,
) -> Result<Value, CommandError> {
    let payload = body.as_object().cloned().unwrap_or_default();
    let rom_ids: Vec<i64> = payload
        .get("rom_ids")
        .and_then(Value::as_array)
        .map(|items| {
            items
                .iter()
                .map(|value| int_of(Some(value)))
                .filter(|value| *value > 0)
                .collect()
        })
        .unwrap_or_default();
    if rom_ids.is_empty() {
        return Err(CommandError::new(400, "No games were named."));
    }
    let config = core.status.config();
    let server_id = active_server_id(config);
    let client = active_client(config)?;
    let outcome = if add {
        client.add_collection_roms(collection_id, &rom_ids)
    } else {
        client.remove_collection_roms(collection_id, &rom_ids)
    };
    outcome.map_err(collection_write_error)?;
    let rows = client.collections().map_err(collection_write_error)?;
    forget_cache_key(core, &format!("collections:{server_id}"));
    let row = rows
        .iter()
        .find(|row| int_of(row.get("id")) == collection_id)
        .map(|row| collection_row(row, false, false))
        .unwrap_or_else(|| json!({}));
    Ok(json!({"collection": row}))
}

/// `GET /api/collections/virtual?type=<kind>`: RomM's metadata-built
/// groupings, one kind at a time.  A server without the endpoint reads empty.
pub fn virtual_collections_from(core: &CoreState, kind: &str) -> Result<Value, CommandError> {
    let kind = if VIRTUAL_KINDS.contains(&kind) {
        kind
    } else {
        VIRTUAL_KINDS[0]
    };
    let config = core.status.config();
    let server_id = active_server_id(config);
    let key = format!("virtual:{kind}:{server_id}");
    if let Some(cached) = cached_payload(core, &key, COLLECTIONS_CACHE_TTL) {
        return Ok(cached);
    }
    let client = active_client(config)?;
    let rows = match client.virtual_collections(kind) {
        Ok(rows) => rows,
        Err(error) if error.status == 404 || error.status == 422 => Vec::new(),
        Err(error) => return Err(CommandError::new(502, error.message)),
    };
    remember_art(core, &server_id, "virtual", &rows);
    let items: Vec<Value> = rows
        .iter()
        .map(|row| collection_row(row, false, true))
        .collect();
    let count = items.len();
    let types: Vec<Value> = VIRTUAL_KINDS.iter().map(|value| json!(value)).collect();
    let data = json!({
        "type": kind,
        "types": types,
        "collections": items,
        "count": count,
    });
    cache_payload(core, &key, &data);
    Ok(data)
}

// -- play next ---------------------------------------------------------------

fn field_truthy(row: &Value, key: &str) -> bool {
    row.get(key)
        .map(crate::domain::config::truthy)
        .unwrap_or(false)
}

/// `GET /api/play-next`: the caller's Play Next queue, a plain RomM collection
/// under that name, created by the first queued game.
pub fn play_next_from(core: &CoreState, fresh: bool) -> Result<Value, CommandError> {
    let config = core.status.config();
    let server_id = active_server_id(config);
    let key = format!("playnext:{server_id}");
    if !fresh {
        if let Some(cached) = cached_payload(core, &key, COLLECTIONS_CACHE_TTL) {
            return Ok(cached);
        }
    }
    let snapshot = collections_from(core, fresh)?;
    let rows: Vec<Value> = snapshot
        .get("collections")
        .and_then(Value::as_array)
        .map(|items| {
            items
                .iter()
                .filter(|item| {
                    !field_truthy(item, "is_smart")
                        && !field_truthy(item, "is_virtual")
                        && or_empty(item.get("name")).trim().to_lowercase()
                            == PLAY_NEXT_NAME.to_lowercase()
                })
                .cloned()
                .collect()
        })
        .unwrap_or_default();
    let client = active_client(config)?;
    let me = cached_me(core, &client, &server_id);
    let me_id = int_of(me.get("id"));
    let me_name = or_empty(me.get("username"));
    let mut selected: Option<&Value> = rows.iter().find(|item| {
        (me_id != 0 && int_of(item.get("user_id")) == me_id)
            || (!me_name.is_empty() && or_empty(item.get("owner")) == me_name)
    });
    if selected.is_none() && rows.len() == 1 && me_id == 0 && me_name.is_empty() {
        selected = Some(&rows[0]);
    }
    let data = match selected {
        Some(row) => {
            let name = or_empty(row.get("name"));
            json!({
                "id": int_of(row.get("id")),
                "name": if name.is_empty() { PLAY_NEXT_NAME.to_string() } else { name },
                "count": int_of(row.get("count")),
                "ids": row
                    .get("rom_ids")
                    .and_then(Value::as_array)
                    .map(|ids| ids.iter().map(|value| int_of(Some(value))).collect::<Vec<i64>>())
                    .unwrap_or_default(),
                "can_write": field_truthy(&snapshot, "can_write"),
            })
        }
        None => json!({
            "id": 0,
            "name": PLAY_NEXT_NAME,
            "count": 0,
            "ids": Vec::<i64>::new(),
            "can_write": field_truthy(&snapshot, "can_write"),
        }),
    };
    cache_payload(core, &key, &data);
    Ok(data)
}

/// `POST /api/roms/{id}/play-next`: queue or dequeue one game, creating the
/// Play Next collection the first time something is queued.
pub fn set_play_next_from(
    core: &CoreState,
    rom_id: i64,
    queued: bool,
) -> Result<Value, CommandError> {
    let config = core.status.config();
    let server_id = active_server_id(config);
    let client = active_client(config)?;
    let current = writable_target(core, &format!("playnext:{server_id}"), play_next_from)?;
    if !field_truthy(&current, "can_write") {
        return Err(CommandError::new(
            403,
            "This RomM token cannot change collections. Play Next needs the collections.write scope: pair RomMArcade again, or use a token that has it.",
        ));
    }
    let mut collection_id = int_of(current.get("id"));
    let mut created_now = false;
    if collection_id == 0 && !queued {
        // Nothing to take out of: creating the queue just to leave it empty
        // would put a stray collection on the person's RomM.
        return Ok(json!({
            "rom_id": rom_id,
            "queued": false,
            "created": false,
            "play_next": current,
        }));
    }
    if collection_id == 0 {
        match client.create_collection(PLAY_NEXT_NAME, "Queued from RomMArcade", false, false) {
            Ok(created) => {
                collection_id = int_of(created.get("id"));
                created_now = true;
                if collection_id == 0 {
                    return Err(CommandError::new(
                        502,
                        "RomM did not return the new Play Next collection.",
                    ));
                }
            }
            Err(error) => {
                // Another account's collection owns the name, or the list moved
                // under us.  Re-read once: an existing queue is the answer, and
                // a real refusal gets its own sentence.
                let again = play_next_from(core, true)?;
                collection_id = int_of(again.get("id"));
                if collection_id == 0 {
                    if error.status == 409 {
                        return Err(CommandError::new(
                            409,
                            "RomM already has a collection named Play Next that this account cannot change. Rename it in RomM, then try again.",
                        ));
                    }
                    return Err(CommandError::new(
                        if error.status != 0 { error.status } else { 502 },
                        error.message,
                    ));
                }
            }
        }
    }
    let outcome = if queued {
        client.add_collection_roms(collection_id, &[rom_id])
    } else {
        client.remove_collection_roms(collection_id, &[rom_id])
    };
    if let Err(error) = outcome {
        // The collection may be gone from RomM: the next try looks again.
        forget_cache_key(core, &format!("playnext:{server_id}"));
        forget_cache_key(core, &format!("collections:{server_id}"));
        if error.status == 403 {
            return Err(CommandError::new(
                403,
                "RomM refused the change: this token needs collections.write.",
            ));
        }
        return Err(CommandError::new(
            if error.status != 0 { error.status } else { 502 },
            error.message,
        ));
    }
    forget_cache_key(core, &format!("collections:{server_id}"));
    let after = if int_of(current.get("id")) == collection_id {
        let after = with_member(current, rom_id, queued);
        cache_payload(core, &format!("playnext:{server_id}"), &after);
        after
    } else {
        play_next_from(core, true)?
    };
    Ok(json!({
        "rom_id": rom_id,
        "queued": queued,
        "created": created_now,
        "play_next": after,
    }))
}

/// `GET /api/roms/by-igdb/{id}`: map an IGDB id to the local game, 404 when
/// RomM does not have that game.
pub fn rom_by_igdb_from(core: &CoreState, igdb_id: i64) -> Result<Value, CommandError> {
    let config = core.status.config();
    let server_id = active_server_id(config);
    let key = format!("igdb:{server_id}:{igdb_id}");
    {
        let state = core
            .notes
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        if let Some((at, value)) = state.achievements.get(&key) {
            if at.elapsed() < IGDB_TTL {
                return Ok(value.clone());
            }
        }
    }
    let client = active_client(config)?;
    let found = client.rom_by_igdb(igdb_id).map_err(|error| {
        CommandError::new(if error.auth_failed() { 401 } else { 502 }, error.message)
    })?;
    let Some(rom) = found else {
        return Err(CommandError::new(
            404,
            "That IGDB game is not in this library.",
        ));
    };
    let id = int_of(rom.get("id"));
    if id == 0 {
        return Err(CommandError::new(
            404,
            "That IGDB game is not in this library.",
        ));
    }
    let payload = json!({"id": id, "name": or_empty(rom.get("name"))});
    core.notes
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
        .achievements
        .insert(key, (Instant::now(), payload.clone()));
    Ok(payload)
}

/// `GET /api/tasks/{id}` and `GET /api/tasks/scan`: RomM task progress.
pub fn task_from(core: &CoreState, task_id: &str) -> Result<Value, CommandError> {
    let client = active_client(core.status.config())?;
    let task = client.task(task_id).map_err(|error| {
        CommandError::new(
            if error.status != 0 { error.status } else { 502 },
            error.message,
        )
    })?;
    Ok(json!({"task": task}))
}

fn platform_choice(platform: &Value) -> Value {
    let raw_fs = or_empty(platform.get("fs_slug"));
    let raw_slug = or_empty(platform.get("slug"));
    let fs_slug = if raw_fs.trim().is_empty() {
        raw_slug.trim().to_string()
    } else {
        raw_fs.trim().to_string()
    };
    let slug = if raw_slug.is_empty() {
        fs_slug.clone()
    } else {
        raw_slug
    };
    let raw_name = or_empty(platform.get("name"));
    let name = if raw_name.is_empty() {
        fs_slug.clone()
    } else {
        raw_name
    };
    let raw_display = or_empty(platform.get("display_name"));
    let display_name = if raw_display.is_empty() {
        name.clone()
    } else {
        raw_display
    };
    json!({
        "fs_slug": fs_slug,
        "slug": slug,
        "name": name,
        "display_name": display_name,
        "family_name": or_empty(platform.get("family_name")),
        "category": or_empty(platform.get("category")),
        "generation": platform.get("generation").cloned().unwrap_or(Value::Null),
        "url_logo": or_empty(platform.get("url_logo")),
    })
}

fn platform_action_error(error: crate::domain::romm::RomMError) -> CommandError {
    if error.status == 403 {
        return CommandError::new(
            403,
            "RomM refused to read the platform catalogue: this client token needs the platforms.read scope. Re-pair RomMArcade, or create a token with that scope in RomM.",
        );
    }
    if error.status == 404 {
        return CommandError::new(
            409,
            "This RomM server does not offer adding platforms from the API. RomM 5.4 or newer is needed.",
        );
    }
    CommandError::new(
        if error.status != 0 { error.status } else { 502 },
        error.message,
    )
}

/// `GET /api/platforms/supported`: RomM's catalogue minus the platforms this
/// library already uses, trimmed for the platform picker.
pub fn supported_platforms_from(core: &CoreState) -> Result<Value, CommandError> {
    let config = core.status.config();
    if config.active_server().is_none() {
        return Err(CommandError::new(400, "No RomM server is configured."));
    }
    let client = active_client(config)?;
    let supported = client
        .supported_platforms()
        .map_err(platform_action_error)?;
    let current = client.platforms().map_err(platform_action_error)?;
    let mut used: std::collections::HashSet<String> = std::collections::HashSet::new();
    for platform in &current {
        for key in ["fs_slug", "slug"] {
            let value = or_empty(platform.get(key)).to_lowercase();
            if !value.is_empty() {
                used.insert(value);
            }
        }
    }
    let mut seen: std::collections::HashSet<String> = std::collections::HashSet::new();
    let mut rows: Vec<Value> = Vec::new();
    for platform in &supported {
        if !platform.is_object() {
            continue;
        }
        let choice = platform_choice(platform);
        let fs_slug = choice["fs_slug"].as_str().unwrap_or("").to_string();
        let slug = choice["slug"].as_str().unwrap_or("").to_string();
        let lower_fs = fs_slug.to_lowercase();
        let lower_slug = slug.to_lowercase();
        if fs_slug.is_empty() || used.contains(&lower_fs) || used.contains(&lower_slug) {
            continue;
        }
        if !seen.insert(lower_fs) {
            continue;
        }
        rows.push(choice);
    }
    rows.sort_by(|left, right| {
        let name = |row: &Value| {
            let display = or_empty(row.get("display_name"));
            let chosen = if display.is_empty() {
                or_empty(row.get("name"))
            } else {
                display
            };
            chosen.to_lowercase()
        };
        name(left)
            .cmp(&name(right))
            .then_with(|| or_empty(left.get("fs_slug")).cmp(&or_empty(right.get("fs_slug"))))
    });
    let available = rows.len();
    let total = supported.len();
    Ok(json!({"platforms": rows, "available": available, "supported": total}))
}

/// `GET /api/roms/{id}/playtime`: the stored play-time summary for one game.
pub fn rom_playtime_payload(core: &CoreState, rom_id: i64) -> Value {
    json!({"playtime": core.state.playtime_summary(rom_id)})
}

/// `POST /api/roms/{id}/playtime/reset`: clear the game's play-time record and
/// answer with the empty summary.
pub fn rom_playtime_reset_payload(core: &CoreState, rom_id: i64) -> Value {
    core.state.reset_playtime(rom_id);
    json!({"playtime": core.state.playtime_summary(rom_id)})
}

// -- achievements -----------------------------------------------------------

const ACHIEVEMENTS_TTL: Duration = Duration::from_secs(300);
const ACHIEVEMENTS_OVERVIEW_TTL: Duration = Duration::from_secs(120);

fn value_truthy(value: Option<&Value>) -> bool {
    value.map(crate::domain::config::truthy).unwrap_or(false)
}

fn progression_entries(progression: Option<&Value>) -> Vec<Value> {
    let Some(progression) = progression else {
        return Vec::new();
    };
    let results = if progression.is_object() {
        progression.get("results").unwrap_or(&Value::Null)
    } else {
        progression
    };
    let entries: Vec<Value> = match results {
        Value::Array(items) => items.clone(),
        Value::Object(map) => map.values().cloned().collect(),
        _ => return Vec::new(),
    };
    let mut rows = Vec::new();
    for entry in entries {
        if !entry.is_object() {
            continue;
        }
        let ra_id = {
            let first = int_of(entry.get("rom_ra_id"));
            if first != 0 {
                first
            } else {
                int_of(entry.get("ra_id"))
            }
        };
        if ra_id != 0 {
            let mut row = entry;
            row["rom_ra_id"] = json!(ra_id);
            rows.push(row);
        }
    }
    rows
}

pub fn earned_achievements(progression: Option<&Value>, ra_id: i64) -> HashMap<i64, Value> {
    let mut earned = HashMap::new();
    if ra_id == 0 {
        return earned;
    }
    for entry in progression_entries(progression) {
        if int_of(entry.get("rom_ra_id")) != ra_id {
            continue;
        }
        let Some(items) = entry.get("earned_achievements").and_then(Value::as_array) else {
            return earned;
        };
        for got in items {
            if !got.is_object() || got.get("ra_id").map(Value::is_null).unwrap_or(true) {
                continue;
            }
            let ident = int_of(got.get("ra_id"));
            if ident != 0 {
                earned.insert(ident, got.clone());
            }
        }
        return earned;
    }
    earned
}

fn achievement_count(rom: &Value) -> i64 {
    let Some(meta) = rom
        .get("merged_ra_metadata")
        .filter(|value| value.is_object())
    else {
        return 0;
    };
    meta.get("achievements")
        .and_then(Value::as_array)
        .map(|rows| rows.iter().filter(|row| row.is_object()).count() as i64)
        .unwrap_or(0)
}

fn percent_rounded(part: i64, total: i64) -> i64 {
    if total == 0 {
        0
    } else {
        ((part as f64) * 100.0 / (total as f64) + 0.5).floor() as i64
    }
}

/// `GET /api/roms/{id}/achievements`: RetroAchievements for one game with the
/// account's earned dates.
pub fn rom_achievements_payload(rom_id: i64, rom: &Value, me: &Value) -> Value {
    let meta = rom
        .get("merged_ra_metadata")
        .filter(|value| value.is_object())
        .cloned()
        .unwrap_or_else(|| json!({}));
    let ra_id = int_of(rom.get("ra_id"));
    let earned = earned_achievements(me.get("ra_progression"), ra_id);
    let mut rows: Vec<Value> = Vec::new();
    if let Some(items) = meta.get("achievements").and_then(Value::as_array) {
        for row in items {
            if !row.is_object() {
                continue;
            }
            let ident = int_of(row.get("ra_id"));
            let got = earned.get(&ident);
            let has_badge = ident != 0
                && (value_truthy(row.get("badge_path")) || value_truthy(row.get("badge_url")));
            let has_lock = ident != 0
                && (value_truthy(row.get("badge_path_lock"))
                    || value_truthy(row.get("badge_url_lock")));
            rows.push(json!({
                "ra_id": ident,
                "title": or_empty(row.get("title")),
                "description": or_empty(row.get("description")),
                "points": int_of(row.get("points")),
                "rarity": int_of(row.get("num_awarded")),
                "rarity_hardcore": int_of(row.get("num_awarded_hardcore")),
                "badge": if has_badge { format!("/api/badge/{rom_id}/{ident}") } else { String::new() },
                "badge_lock": if has_lock { format!("/api/badge/{rom_id}/{ident}?lock=1") } else { String::new() },
                "badge_path": or_empty(row.get("badge_path")),
                "badge_url": or_empty(row.get("badge_url")),
                "badge_path_lock": or_empty(row.get("badge_path_lock")),
                "badge_url_lock": or_empty(row.get("badge_url_lock")),
                "type": or_empty(row.get("type")),
                "earned": got.and_then(|got| got.get("date")).map(|value| or_empty(Some(value))).unwrap_or_default(),
                "earned_hardcore": got.and_then(|got| got.get("date_hardcore")).map(|value| or_empty(Some(value))).unwrap_or_default(),
            }));
        }
    }
    let earned_rows: Vec<&Value> = rows
        .iter()
        .filter(|row| {
            !row.get("earned")
                .and_then(Value::as_str)
                .unwrap_or("")
                .is_empty()
        })
        .collect();
    let types = |name: &str| {
        rows.iter()
            .filter(|row| row.get("type").and_then(Value::as_str) == Some(name))
            .count()
    };
    json!({
        "rom_id": rom_id,
        "ra_id": ra_id,
        "ra_username": or_empty(me.get("ra_username")),
        "linked": value_truthy(me.get("ra_username")),
        "count": rows.len(),
        "earned": earned_rows.len(),
        "hardcore": earned_rows.iter().filter(|row| value_truthy(row.get("earned_hardcore"))).count(),
        "points": rows.iter().map(|row| int_of(row.get("points"))).sum::<i64>(),
        "points_earned": earned_rows.iter().map(|row| int_of(row.get("points"))).sum::<i64>(),
        "locked": rows.len() - earned_rows.len(),
        "types": {
            "progression": types("progression"),
            "missable": types("missable"),
            "win_condition": types("win_condition"),
        },
        "achievements": rows,
    })
}

/// `GET /api/achievements`: the RetroAchievements trophy case across the
/// library, matched on `ra_id` from the library rows and `/api/users/me`.
pub fn achievements_overview_payload(library: &[Value], me: &Value) -> Value {
    let progression = progression_entries(me.get("ra_progression"));
    let mut by_ra: HashMap<i64, Value> = HashMap::new();
    for row in &progression {
        by_ra.insert(int_of(row.get("rom_ra_id")), row.clone());
    }
    let mut games: Vec<Value> = Vec::new();
    for rom in library {
        if value_truthy(rom.get("hidden_sibling")) {
            continue;
        }
        let ra_id = int_of(rom.get("ra_id"));
        let prog = if ra_id != 0 { by_ra.get(&ra_id) } else { None };
        let mut total = achievement_count(rom);
        if let Some(prog) = prog {
            total = total.max(int_of(prog.get("max_possible")));
        }
        if total == 0 && prog.is_none() {
            continue;
        }
        let mut earned_ids: std::collections::HashSet<i64> = std::collections::HashSet::new();
        if let Some(prog) = prog {
            if let Some(items) = prog.get("earned_achievements").and_then(Value::as_array) {
                for got in items {
                    if !got.is_object() {
                        continue;
                    }
                    let ident = {
                        let first = int_of(got.get("ra_id"));
                        if first != 0 {
                            first
                        } else {
                            int_of(got.get("id"))
                        }
                    };
                    if ident != 0 {
                        earned_ids.insert(ident);
                    }
                }
            }
        }
        let mut earned = prog
            .map(|value| int_of(value.get("num_awarded")))
            .unwrap_or(0);
        if prog.is_some() && earned == 0 {
            earned = earned_ids.len() as i64;
        }
        earned = if total > 0 {
            earned.clamp(0, total)
        } else {
            earned.max(0)
        };
        let mut hardcore = prog
            .map(|value| int_of(value.get("num_awarded_hardcore")))
            .unwrap_or(0);
        hardcore = if total > 0 {
            hardcore.clamp(0, total)
        } else {
            hardcore.max(0)
        };
        let meta = rom
            .get("merged_ra_metadata")
            .filter(|value| value.is_object());
        let rows: Vec<&Value> = meta
            .and_then(|meta| meta.get("achievements"))
            .and_then(Value::as_array)
            .map(|items| items.iter().filter(|row| row.is_object()).collect())
            .unwrap_or_default();
        let points: i64 = rows.iter().map(|row| int_of(row.get("points"))).sum();
        let points_earned: i64 = rows
            .iter()
            .filter(|row| earned_ids.contains(&int_of(row.get("ra_id"))))
            .map(|row| int_of(row.get("points")))
            .sum();
        let name = {
            let first = or_empty(rom.get("name"));
            if first.is_empty() {
                or_empty(rom.get("fs_name"))
            } else {
                first
            }
        };
        let platform_name = {
            let first = or_empty(rom.get("platform_display_name"));
            if first.is_empty() {
                or_empty(rom.get("platform_name"))
            } else {
                first
            }
        };
        games.push(json!({
            "id": int_of(rom.get("id")),
            "name": name,
            "platform_name": platform_name,
            "platform_fs_slug": or_empty(rom.get("platform_fs_slug")),
            "cover": value_truthy(rom.get("path_cover_large")) || value_truthy(rom.get("url_cover")),
            "ra_id": ra_id,
            "earned": earned,
            "total": total,
            "hardcore": hardcore,
            "points": points,
            "points_earned": points_earned,
            "percent": percent_rounded(earned, total),
            "completed": total > 0 && earned >= total,
            "last_awarded": prog.map(|value| or_empty(value.get("most_recent_awarded_date"))).unwrap_or_default(),
        }));
    }
    games.sort_by(|left, right| {
        let played = |row: &Value| if int_of(row.get("earned")) > 0 { 0 } else { 1 };
        let percent = |row: &Value| -int_of(row.get("percent"));
        let name = |row: &Value| {
            row.get("name")
                .and_then(Value::as_str)
                .unwrap_or("")
                .to_lowercase()
        };
        played(left)
            .cmp(&played(right))
            .then_with(|| percent(left).cmp(&percent(right)))
            .then_with(|| name(left).cmp(&name(right)))
            .then_with(|| int_of(left.get("id")).cmp(&int_of(right.get("id"))))
    });
    let earned_total: i64 = games.iter().map(|row| int_of(row.get("earned"))).sum();
    let total_all: i64 = games.iter().map(|row| int_of(row.get("total"))).sum();
    let points_total: i64 = games.iter().map(|row| int_of(row.get("points"))).sum();
    let points_earned_total: i64 = games
        .iter()
        .map(|row| int_of(row.get("points_earned")))
        .sum();
    let hardcore_total: i64 = games.iter().map(|row| int_of(row.get("hardcore"))).sum();
    let count_where =
        |predicate: &dyn Fn(&Value) -> bool| games.iter().filter(|row| predicate(row)).count();
    json!({
        "ra_username": or_empty(me.get("ra_username")),
        "linked": value_truthy(me.get("ra_username")),
        "totals": {
            "games": games.len(),
            "played": count_where(&|row| int_of(row.get("earned")) > 0),
            "completed": count_where(&|row| value_truthy(row.get("completed"))),
            "earned": earned_total,
            "total": total_all,
            "hardcore": hardcore_total,
            "points": points_total,
            "points_earned": points_earned_total,
            "percent": percent_rounded(earned_total, total_all),
            "points_percent": percent_rounded(points_earned_total, points_total),
        },
        "games": games,
    })
}

pub fn rom_achievements_from(
    core: &CoreState,
    rom_id: i64,
    fresh: bool,
) -> Result<Value, CommandError> {
    let config = core.status.config();
    let server_id = active_server_id(config);
    let key = format!("ach:{server_id}:{rom_id}");
    if !fresh {
        let state = core
            .notes
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        if let Some((at, value)) = state.achievements.get(&key) {
            if at.elapsed() < ACHIEVEMENTS_TTL {
                return Ok(value.clone());
            }
        }
    }
    let client = active_client(config)?;
    let rom = client.rom(rom_id).map_err(|error| {
        CommandError::new(if error.status == 404 { 404 } else { 502 }, error.message)
    })?;
    let me = cached_me(core, &client, &server_id);
    let payload = rom_achievements_payload(rom_id, &rom, &me);
    core.notes
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
        .achievements
        .insert(key, (Instant::now(), payload.clone()));
    Ok(payload)
}

pub fn achievements_overview_from(core: &CoreState, fresh: bool) -> Result<Value, CommandError> {
    let config = core.status.config();
    let server_id = active_server_id(config);
    let key = format!("{server_id}:overview");
    if !fresh {
        let state = core
            .notes
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        if let Some((at, value)) = state.achievements.get(&key) {
            if at.elapsed() < ACHIEVEMENTS_OVERVIEW_TTL {
                return Ok(value.clone());
            }
        }
    }
    let client = active_client(config)?;
    let library = library_items(core)?;
    let me = cached_me(core, &client, &server_id);
    let payload = achievements_overview_payload(&library, &me);
    core.notes
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
        .achievements
        .insert(key, (Instant::now(), payload.clone()));
    Ok(payload)
}

// -- log tail ---------------------------------------------------------------

/// `GET /api/log`: the last `lines` of the service log, read from at most the
/// final 256 KiB like Python's `_tail`.
pub fn log_tail_payload(path: &std::path::Path, lines: usize) -> Value {
    let empty = json!({"lines": []});
    let Ok(mut file) = std::fs::File::open(path) else {
        return empty;
    };
    let Ok(size) = file.seek(SeekFrom::End(0)) else {
        return empty;
    };
    let start = size.saturating_sub(256 * 1024);
    if file.seek(SeekFrom::Start(start)).is_err() {
        return empty;
    }
    let mut bytes = Vec::new();
    if file.read_to_end(&mut bytes).is_err() {
        return empty;
    }
    let text = String::from_utf8_lossy(&bytes);
    let all: Vec<String> = text.lines().map(str::to_string).collect();
    let skip = all.len().saturating_sub(lines);
    json!({"lines": all[skip..].to_vec()})
}

// -- notes ------------------------------------------------------------------

const NOTES_CACHE_TTL: Duration = Duration::from_secs(30);
const ME_CACHE_TTL: Duration = Duration::from_secs(300);

pub(crate) fn int_of(value: Option<&Value>) -> i64 {
    match value {
        Some(Value::Number(number)) => number
            .as_i64()
            .or_else(|| number.as_f64().map(|float| float as i64))
            .unwrap_or(0),
        Some(Value::String(text)) => text.trim().parse::<i64>().unwrap_or(0),
        Some(Value::Bool(flag)) => i64::from(*flag),
        _ => 0,
    }
}

/// `str(value or "")` for the scalar fields notes carry.
pub(crate) fn or_empty(value: Option<&Value>) -> String {
    match value {
        None | Some(Value::Null) => String::new(),
        Some(Value::Bool(false)) => String::new(),
        Some(Value::Number(number)) if number.as_f64() == Some(0.0) => String::new(),
        Some(Value::String(text)) => text.clone(),
        Some(other) => crate::domain::config::py_string(other),
    }
}

/// What is kept per server goes by this.  An account added beside the first
/// one has a name of its own here, so nothing read as one is shown to another.
pub(crate) fn active_server_id(config: &ConfigStore) -> String {
    let Some(server) = config.active_server() else {
        return String::new();
    };
    let id = or_empty(server.get("id"));
    match crate::domain::config::own_account(&server) {
        Some(user) if !id.is_empty() => format!("{id}-u{user}"),
        _ => id,
    }
}

pub(crate) fn active_client(config: &ConfigStore) -> Result<RomMClient, CommandError> {
    let Some(server) = config.active_server() else {
        return Err(CommandError::new(409, "No RomM server is configured yet."));
    };
    let url = server.get("url").and_then(Value::as_str).unwrap_or("");
    let auth = server
        .get("auth")
        .filter(|value| !value.is_null())
        .cloned()
        .unwrap_or_else(|| json!({"mode": "none"}));
    let tls_verify = server
        .get("tls_verify")
        .map(crate::domain::config::truthy)
        .unwrap_or(true);
    RomMClient::new(url, Some(auth), tls_verify, None)
        .map_err(|error| CommandError::new(400, error.0))
}

/// The notes panel's payload: RomM's rows as the signed-in user sees them.
pub fn notes_payload(rom_id: i64, rows: &[Value], me: &Value, can_write: Option<bool>) -> Value {
    let mine = int_of(me.get("id"));
    let username = me
        .get("username")
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_string();
    let mut notes: Vec<Value> = rows
        .iter()
        .filter(|note| note.is_object())
        .map(|note| {
            let author = int_of(note.get("user_id"));
            let tags: Vec<Value> = note
                .get("tags")
                .and_then(Value::as_array)
                .map(|items| {
                    items
                        .iter()
                        .map(crate::domain::config::py_string)
                        .filter(|tag| !tag.is_empty())
                        .map(Value::String)
                        .collect()
                })
                .unwrap_or_default();
            json!({
                "id": int_of(note.get("id")),
                "title": or_empty(note.get("title")),
                "content": or_empty(note.get("content")),
                "is_public": note.get("is_public").map(crate::domain::config::truthy).unwrap_or(false),
                "tags": tags,
                "created_at": or_empty(note.get("created_at")),
                "updated_at": or_empty(note.get("updated_at")),
                "username": or_empty(note.get("username")),
                "user_id": author,
                "mine": mine != 0 && author == mine,
            })
        })
        .collect();
    notes.sort_by(|left, right| {
        let key = |note: &Value| {
            let updated = note.get("updated_at").and_then(Value::as_str).unwrap_or("");
            if updated.is_empty() {
                note.get("created_at")
                    .and_then(Value::as_str)
                    .unwrap_or("")
                    .to_string()
            } else {
                updated.to_string()
            }
        };
        key(right).cmp(&key(left))
    });
    let mut data = json!({
        "rom_id": rom_id,
        "count": notes.len(),
        "notes": notes,
        "user": {"id": mine, "username": username},
        "can_write": match can_write {
            Some(value) => json!(value),
            None => Value::Null,
        },
    });
    if can_write == Some(false) {
        data["reason"] = json!(
            "RomM only lets a token with roms.user.write change notes. This pairing cannot write them: pair RomMArcade again (Settings → Server → Pair) or add the scope to its token in RomM."
        );
    }
    data
}

fn notes_key(server_id: &str, rom_id: i64) -> String {
    format!("{server_id}:{rom_id}")
}

fn cached_me(core: &CoreState, client: &RomMClient, server_id: &str) -> Value {
    {
        let state = core
            .notes
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        if let Some((at, value)) = state.me.get(server_id) {
            if at.elapsed() < ME_CACHE_TTL {
                return value.clone();
            }
        }
    }
    let me = match client.me() {
        Ok(value) if value.is_object() => value,
        _ => json!({}),
    };
    core.notes
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
        .me
        .insert(server_id.to_string(), (Instant::now(), me.clone()));
    me
}

/// The next look asks RomM for the account and its awards again.
pub(super) fn forget_progress(core: &CoreState) {
    let mut state = core.notes.lock().unwrap_or_else(|held| held.into_inner());
    state.me.clear();
    state.achievements.clear();
}

pub fn rom_notes_from(core: &CoreState, rom_id: i64, fresh: bool) -> Result<Value, CommandError> {
    let config = core.status.config();
    let server_id = active_server_id(config);
    let key = notes_key(&server_id, rom_id);
    if !fresh {
        let state = core
            .notes
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        if let Some((at, value)) = state.rows.get(&key) {
            if at.elapsed() < NOTES_CACHE_TTL {
                return Ok(value.clone());
            }
        }
    }
    let client = active_client(config)?;
    let rows = client
        .notes(rom_id)
        .map_err(|error| CommandError::new(502, error.message))?;
    let me = cached_me(core, &client, &server_id);
    let can_write = core
        .notes
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
        .writable
        .get(&server_id)
        .copied();
    let payload = notes_payload(rom_id, &rows, &me, can_write);
    core.notes
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
        .rows
        .insert(key, (Instant::now(), payload.clone()));
    Ok(payload)
}

fn set_note_capability(core: &CoreState, writable: bool) {
    let server_id = active_server_id(core.status.config());
    let mut state = core
        .notes
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner());
    state.writable.insert(server_id, writable);
    state.rows.clear();
}

fn forget_notes(core: &CoreState, rom_id: i64) {
    let mut state = core
        .notes
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner());
    let suffix = format!(":{rom_id}");
    state.rows.retain(|key, _| !key.ends_with(&suffix));
}

#[derive(Debug)]
pub struct NoteInput {
    pub title: String,
    pub content: String,
    pub note_id: i64,
    pub tags: Vec<String>,
    pub is_public: bool,
}

pub fn note_input(body: &Value, note_override: Option<i64>) -> Result<NoteInput, CommandError> {
    let field = |key: &str| body.get(key);
    let title = or_empty(field("title")).trim().to_string();
    if title.is_empty() {
        return Err(CommandError::new(400, "Give the note a title."));
    }
    if title.chars().count() > 200 {
        return Err(CommandError::new(
            400,
            "Keep the note title under 200 characters.",
        ));
    }
    let content = or_empty(field("content"));
    if content.chars().count() > 20000 {
        return Err(CommandError::new(
            400,
            "That note is too long for RomM (20,000 characters).",
        ));
    }
    let tags: Vec<String> = field("tags")
        .and_then(Value::as_array)
        .map(|items| {
            items
                .iter()
                .map(|tag| crate::domain::config::py_string(tag).trim().to_string())
                .filter(|tag| !tag.is_empty())
                .collect()
        })
        .unwrap_or_default();
    Ok(NoteInput {
        title,
        content,
        note_id: note_override.unwrap_or_else(|| int_of(field("note_id"))),
        tags,
        is_public: field("is_public")
            .map(crate::domain::config::truthy)
            .unwrap_or(false),
    })
}

pub fn save_note_from(
    core: &CoreState,
    rom_id: i64,
    note_override: Option<i64>,
    body: &Value,
) -> Result<Value, CommandError> {
    let input = note_input(body, note_override)?;
    let client = active_client(core.status.config())?;
    let outcome = if input.note_id != 0 {
        client.update_note(
            rom_id,
            input.note_id,
            &input.title,
            &input.content,
            input.is_public,
            &input.tags,
        )
    } else {
        client.create_note(
            rom_id,
            &input.title,
            &input.content,
            input.is_public,
            &input.tags,
        )
    };
    let note = match outcome {
        Ok(note) => note,
        Err(error) if error.status == 403 => {
            set_note_capability(core, false);
            return Err(CommandError::new(
                400,
                "RomM refused the note: this client token needs the roms.user.write scope. Pair RomMArcade again, or add the scope to its token in RomM.",
            ));
        }
        Err(error) => {
            let status = if matches!(error.status, 400 | 404 | 409 | 422) {
                409
            } else {
                502
            };
            return Err(CommandError::new(status, error.message));
        }
    };
    set_note_capability(core, true);
    forget_notes(core, rom_id);
    let list = rom_notes_from(core, rom_id, true)?;
    let mut out = json!({"note": if note.is_object() { note } else { json!({}) }});
    if let (Some(map), Some(list_map)) = (out.as_object_mut(), list.as_object()) {
        for (key, value) in list_map {
            map.insert(key.clone(), value.clone());
        }
    }
    Ok(out)
}

pub fn delete_note_from(
    core: &CoreState,
    rom_id: i64,
    note_id: i64,
) -> Result<Value, CommandError> {
    let client = active_client(core.status.config())?;
    match client.delete_note(rom_id, note_id) {
        Ok(_) => {
            forget_notes(core, rom_id);
            rom_notes_from(core, rom_id, true)
        }
        Err(error) if error.status == 403 => {
            set_note_capability(core, false);
            Err(CommandError::new(
                400,
                "RomM refused to delete the note: this client token needs the roms.user.write scope.",
            ))
        }
        Err(error) => {
            let status = if error.status == 404 { 404 } else { 502 };
            Err(CommandError::new(status, error.message))
        }
    }
}

// -- Tauri command wrappers ----------------------------------------------

#[tauri::command]
pub fn core_emulation_status(core: tauri::State<'_, Arc<CoreState>>) -> Value {
    emulation_status_from(&core.native, core.status.config())
}

#[tauri::command]
pub fn core_emulation_layout(
    core: tauri::State<'_, Arc<CoreState>>,
) -> Result<Value, CommandError> {
    emulation_layout_from(&core.native, core.status.config())
}

#[tauri::command]
pub fn core_emulation_launch_plan(
    core: tauri::State<'_, Arc<CoreState>>,
    args: Option<Value>,
) -> Result<Value, CommandError> {
    emulation_launch_plan_from(
        &core.native,
        core.status.config(),
        &args.unwrap_or_else(|| json!({})),
    )
}

#[tauri::command]
pub fn core_emulation_layout_set(
    core: tauri::State<'_, Arc<CoreState>>,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    let layout = emulation_layout_set_from(
        &core.native,
        core.status.config(),
        &body.unwrap_or_else(|| json!({})),
    )?;
    // Every platform's folder may have moved.
    core.emulation.changed();
    Ok(layout)
}

#[tauri::command]
pub fn core_emulation_emulators(
    core: tauri::State<'_, Arc<CoreState>>,
    platform: Option<String>,
) -> Result<Value, CommandError> {
    emulation_emulators_from(
        &core.native,
        core.status.config(),
        platform.as_deref().unwrap_or(""),
    )
}

#[tauri::command]
pub fn core_emulation_input(
    core: tauri::State<'_, Arc<CoreState>>,
    platform: String,
) -> Result<Value, CommandError> {
    emulation_input_from(&core, &platform)
}

#[tauri::command]
pub fn core_emulation_prepare_input(
    core: tauri::State<'_, Arc<CoreState>>,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    emulation_prepare_input_from(&core, &body.unwrap_or_else(|| json!({})))
}

#[tauri::command]
pub fn core_emulation_bios(
    core: tauri::State<'_, Arc<CoreState>>,
    platform: Option<String>,
    emulator: Option<String>,
) -> Result<Value, CommandError> {
    emulation_bios_from(
        &core.native,
        core.status.config(),
        platform.as_deref().unwrap_or(""),
        emulator.as_deref().unwrap_or(""),
    )
}

#[tauri::command]
pub fn core_emulation_saves(
    core: tauri::State<'_, Arc<CoreState>>,
    platform: Option<String>,
    emulator: Option<String>,
    checksum: Option<bool>,
    include_missing: Option<bool>,
) -> Result<Value, CommandError> {
    emulation_saves_from(
        &core.native,
        core.status.config(),
        platform.as_deref().unwrap_or(""),
        emulator.as_deref().unwrap_or(""),
        checksum.unwrap_or(false),
        include_missing.unwrap_or(false),
    )
}

#[tauri::command]
pub fn core_emulation_configs(
    core: tauri::State<'_, Arc<CoreState>>,
    args: Option<Value>,
) -> Result<Value, CommandError> {
    emulation_configs_from(
        &core.native,
        core.status.config(),
        &args.unwrap_or_else(|| json!({})),
    )
}

#[tauri::command]
pub fn core_favorites(
    core: tauri::State<'_, Arc<CoreState>>,
    fresh: Option<bool>,
) -> Result<Value, CommandError> {
    favorites_from(&core, fresh.unwrap_or(false))
}

#[tauri::command]
pub fn core_set_favorite(
    core: tauri::State<'_, Arc<CoreState>>,
    rom: i64,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    let favorite = match body
        .as_ref()
        .and_then(Value::as_object)
        .and_then(|map| map.get("favorite"))
    {
        None | Some(Value::Null) => true,
        Some(value) => crate::domain::config::truthy(value),
    };
    set_favorite_from(&core, rom, favorite)
}

#[tauri::command]
pub fn core_collections(
    core: tauri::State<'_, Arc<CoreState>>,
    fresh: Option<bool>,
) -> Result<Value, CommandError> {
    collections_from(&core, fresh.unwrap_or(false))
}

#[tauri::command]
pub fn core_collection_get(
    core: tauri::State<'_, Arc<CoreState>>,
    id: i64,
) -> Result<Value, CommandError> {
    collection_get_from(&core, id)
}

#[tauri::command]
pub fn core_collection_create(
    core: tauri::State<'_, Arc<CoreState>>,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    collection_create_from(&core, &body.unwrap_or_else(|| json!({})))
}

#[tauri::command]
pub fn core_collection_update(
    core: tauri::State<'_, Arc<CoreState>>,
    id: i64,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    collection_update_from(&core, id, &body.unwrap_or_else(|| json!({})))
}

#[tauri::command]
pub fn core_collection_delete(
    core: tauri::State<'_, Arc<CoreState>>,
    id: i64,
) -> Result<Value, CommandError> {
    collection_delete_from(&core, id)
}

#[tauri::command]
pub fn core_collection_roms_add(
    core: tauri::State<'_, Arc<CoreState>>,
    id: i64,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    collection_membership_from(&core, id, &body.unwrap_or_else(|| json!({})), true)
}

#[tauri::command]
pub fn core_collection_roms_remove(
    core: tauri::State<'_, Arc<CoreState>>,
    id: i64,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    collection_membership_from(&core, id, &body.unwrap_or_else(|| json!({})), false)
}

#[tauri::command]
pub fn core_virtual_collections(
    core: tauri::State<'_, Arc<CoreState>>,
    kind: Option<String>,
) -> Result<Value, CommandError> {
    virtual_collections_from(&core, kind.as_deref().unwrap_or(""))
}

#[tauri::command]
pub fn core_play_next(
    core: tauri::State<'_, Arc<CoreState>>,
    fresh: Option<bool>,
) -> Result<Value, CommandError> {
    play_next_from(&core, fresh.unwrap_or(false))
}

#[tauri::command]
pub fn core_set_play_next(
    core: tauri::State<'_, Arc<CoreState>>,
    rom: i64,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    let queued = match body
        .as_ref()
        .and_then(Value::as_object)
        .and_then(|map| map.get("queued"))
    {
        None | Some(Value::Null) => true,
        Some(value) => crate::domain::config::truthy(value),
    };
    set_play_next_from(&core, rom, queued)
}

#[tauri::command]
pub fn core_rom_by_igdb(
    core: tauri::State<'_, Arc<CoreState>>,
    igdb: i64,
) -> Result<Value, CommandError> {
    rom_by_igdb_from(&core, igdb)
}

#[tauri::command]
pub fn core_task(
    core: tauri::State<'_, Arc<CoreState>>,
    id: String,
) -> Result<Value, CommandError> {
    task_from(&core, &id)
}

#[tauri::command]
pub fn core_supported_platforms(
    core: tauri::State<'_, Arc<CoreState>>,
) -> Result<Value, CommandError> {
    supported_platforms_from(&core)
}

#[tauri::command]
pub fn core_installs(core: tauri::State<'_, Arc<CoreState>>) -> Result<Value, CommandError> {
    installs_payload(&core)
}

#[tauri::command]
pub fn core_installs_repair(core: tauri::State<'_, Arc<CoreState>>) -> Result<Value, CommandError> {
    installs_repair_payload(&core)
}

#[tauri::command]
pub fn core_rom_playtime(core: tauri::State<'_, Arc<CoreState>>, rom: i64) -> Value {
    rom_playtime_payload(&core, rom)
}

#[tauri::command]
pub fn core_rom_playtime_reset(core: tauri::State<'_, Arc<CoreState>>, rom: i64) -> Value {
    rom_playtime_reset_payload(&core, rom)
}

#[tauri::command]
pub fn core_genres(
    core: tauri::State<'_, Arc<CoreState>>,
    query: super::shelf::Query,
) -> Result<Value, CommandError> {
    genres_from(&core, &query)
}

#[tauri::command]
pub fn core_history(core: tauri::State<'_, Arc<CoreState>>) -> Result<Value, CommandError> {
    game_history_from(&core)
}

#[tauri::command]
pub fn core_rom_achievements(
    core: tauri::State<'_, Arc<CoreState>>,
    rom: i64,
    fresh: Option<bool>,
) -> Result<Value, CommandError> {
    rom_achievements_from(&core, rom, fresh.unwrap_or(false))
}

#[tauri::command]
pub fn core_achievements(
    core: tauri::State<'_, Arc<CoreState>>,
    fresh: Option<bool>,
) -> Result<Value, CommandError> {
    achievements_overview_from(&core, fresh.unwrap_or(false))
}

#[tauri::command]
pub fn core_rom_notes(
    core: tauri::State<'_, Arc<CoreState>>,
    rom: i64,
    fresh: Option<bool>,
) -> Result<Value, CommandError> {
    rom_notes_from(&core, rom, fresh.unwrap_or(false))
}

#[tauri::command]
pub fn core_rom_note_save(
    core: tauri::State<'_, Arc<CoreState>>,
    rom: i64,
    note: Option<i64>,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    save_note_from(&core, rom, note, &body.unwrap_or_else(|| json!({})))
}

#[tauri::command]
pub fn core_rom_note_delete(
    core: tauri::State<'_, Arc<CoreState>>,
    rom: i64,
    note: i64,
) -> Result<Value, CommandError> {
    delete_note_from(&core, rom, note)
}

#[tauri::command]
pub fn core_log_tail(lines: Option<i64>) -> Value {
    let count = lines.unwrap_or(200).clamp(10, 2000) as usize;
    log_tail_payload(&crate::domain::paths::log_path(), count)
}

#[tauri::command]
pub fn core_config_get(status: tauri::State<'_, Arc<StatusService>>, fresh: Option<bool>) -> Value {
    config_get_payload(&status, fresh.unwrap_or(false))
}

#[tauri::command]
pub fn core_debug(status: tauri::State<'_, Arc<StatusService>>) -> Value {
    debug_payload(&status)
}

#[tauri::command]
pub fn core_displays(status: tauri::State<'_, Arc<StatusService>>) -> Value {
    displays_payload(&status)
}

#[tauri::command]
pub fn core_controllers(
    status: tauri::State<'_, Arc<StatusService>>,
    fresh: Option<bool>,
) -> Value {
    controllers_payload(&status, fresh.unwrap_or(false))
}

#[tauri::command]
pub fn core_music_home(
    core: tauri::State<'_, Arc<CoreState>>,
    fresh: Option<bool>,
) -> Result<Value, CommandError> {
    music_home_from(&core, fresh.unwrap_or(false))
}

#[tauri::command]
pub fn core_music_games(
    core: tauri::State<'_, Arc<CoreState>>,
    params: Option<Value>,
) -> Result<Value, CommandError> {
    music_games_from(&core, &params.unwrap_or_else(|| json!({})))
}

#[tauri::command]
pub fn core_music_facets(
    core: tauri::State<'_, Arc<CoreState>>,
    kind: String,
    params: Option<Value>,
) -> Result<Value, CommandError> {
    music_facets_from(&core, &kind, &params.unwrap_or_else(|| json!({})))
}

#[tauri::command]
pub fn core_music_playlists(core: tauri::State<'_, Arc<CoreState>>) -> Result<Value, CommandError> {
    music_playlists_from(&core)
}

#[tauri::command]
pub fn core_music_favorite(
    core: tauri::State<'_, Arc<CoreState>>,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    set_music_favorite_from(&core, &body.unwrap_or_else(|| json!({})))
}

pub(crate) fn focus_main_window(app: &tauri::AppHandle) {
    use tauri::Manager;
    if let Some(window) = app.get_webview_window("main") {
        #[cfg(desktop)]
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

#[tauri::command]
pub fn core_deeplink_get(core: tauri::State<'_, Arc<CoreState>>, app: tauri::AppHandle) -> Value {
    let payload = deeplink_take_payload(&core);
    if !payload["target"].is_null() {
        // Taking a target is the shell saying "here it is": bring the window
        // forward like the Python service's focus hook does.
        focus_main_window(&app);
    }
    payload
}

#[tauri::command]
pub fn core_deeplink_push(
    core: tauri::State<'_, Arc<CoreState>>,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    deeplink_push_payload(&core, &body.unwrap_or_else(|| json!({})))
}

#[tauri::command]
pub fn core_rom_similar(
    core: tauri::State<'_, Arc<CoreState>>,
    rom: i64,
    fresh: Option<bool>,
) -> Result<Value, CommandError> {
    similar_roms_from(&core, rom, fresh.unwrap_or(false))
}

#[tauri::command]
pub fn core_highscores_status(
    status: tauri::State<'_, Arc<StatusService>>,
    app: tauri::AppHandle,
) -> Value {
    let resource = {
        use tauri::Manager;
        app.path().resource_dir().ok()
    };
    crate::domain::highscores::status_payload(status.config(), resource.as_deref())
}

#[tauri::command]
pub fn core_rom_media(
    core: tauri::State<'_, Arc<CoreState>>,
    rom: i64,
    fresh: Option<bool>,
) -> Result<Value, CommandError> {
    rom_media_from(&core, rom, fresh.unwrap_or(false))
}

#[tauri::command]
pub fn core_rom_rescan(
    core: tauri::State<'_, Arc<CoreState>>,
    rom: i64,
) -> Result<Value, CommandError> {
    rescan_rom_from(&core, rom)
}

#[tauri::command]
pub fn core_rom_file_delete(
    core: tauri::State<'_, Arc<CoreState>>,
    rom: i64,
    file: i64,
) -> Result<Value, CommandError> {
    delete_rom_file_from(&core, rom, file)
}

#[tauri::command]
pub fn core_soundtrack_inspect(body: Option<Value>) -> Result<Value, CommandError> {
    inspect_soundtrack_payload(&body.unwrap_or_else(|| json!({})))
}

#[tauri::command]
pub fn core_firmware(
    core: tauri::State<'_, Arc<CoreState>>,
    platform: i64,
) -> Result<Value, CommandError> {
    firmware_from(&core, platform)
}

#[tauri::command]
pub fn core_firmware_delete(
    core: tauri::State<'_, Arc<CoreState>>,
    firmware: i64,
) -> Result<Value, CommandError> {
    delete_firmware_from(&core, firmware)
}

#[tauri::command]
pub async fn core_firmware_upload(
    core: tauri::State<'_, Arc<CoreState>>,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    let core = core.inner().clone();
    let body = body.unwrap_or_else(|| json!({}));
    tauri::async_runtime::spawn_blocking(move || upload_firmware_from(&core, &body))
        .await
        .map_err(|error| CommandError::new(500, format!("firmware upload failed: {error}")))?
}

#[tauri::command]
pub fn core_rom_doc_upload(
    core: tauri::State<'_, Arc<CoreState>>,
    rom: i64,
    category: String,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    upload_rom_doc_from(&core, rom, &category, &body.unwrap_or_else(|| json!({})))
}

#[tauri::command]
pub fn core_rom_gamefaqs(
    core: tauri::State<'_, Arc<CoreState>>,
    rom: i64,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    add_gamefaqs_walkthrough_from(&core, rom, &body.unwrap_or_else(|| json!({})))
}

#[tauri::command]
pub fn core_rom_doc_delete(
    core: tauri::State<'_, Arc<CoreState>>,
    rom: i64,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    delete_rom_doc_from(&core, rom, &body.unwrap_or_else(|| json!({})))
}

#[tauri::command]
pub fn core_rom_manual_redownload(
    core: tauri::State<'_, Arc<CoreState>>,
    rom: i64,
) -> Result<Value, CommandError> {
    redownload_manual_from(&core, rom)
}

#[tauri::command]
pub fn core_rom_manual_delete(
    core: tauri::State<'_, Arc<CoreState>>,
    rom: i64,
) -> Result<Value, CommandError> {
    delete_scraped_manual_from(&core, rom)
}

#[tauri::command]
pub fn core_rom_screenshot_upload(
    core: tauri::State<'_, Arc<CoreState>>,
    rom: i64,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    upload_rom_screenshot_from(&core, rom, &body.unwrap_or_else(|| json!({})))
}

#[tauri::command]
pub fn core_rom_screenshot_delete(
    core: tauri::State<'_, Arc<CoreState>>,
    rom: i64,
    screenshot: i64,
) -> Result<Value, CommandError> {
    delete_rom_screenshot_from(&core, rom, screenshot)
}

#[tauri::command]
pub fn core_config_test(
    status: tauri::State<'_, Arc<StatusService>>,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    config_test_payload(&status, &body.unwrap_or_else(|| json!({})))
}

#[tauri::command]
pub fn core_servers_list(status: tauri::State<'_, Arc<StatusService>>) -> Value {
    servers_list_payload(&status)
}

#[tauri::command]
pub fn core_servers_add(
    status: tauri::State<'_, Arc<StatusService>>,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    servers_add_payload(&status, &body.unwrap_or_else(|| json!({})))
}

#[tauri::command]
pub fn core_servers_remove(
    status: tauri::State<'_, Arc<StatusService>>,
    id: String,
) -> Result<Value, CommandError> {
    servers_remove_payload(&status, &id)
}

#[tauri::command]
pub fn core_servers_activate(
    status: tauri::State<'_, Arc<StatusService>>,
    id: String,
) -> Result<Value, CommandError> {
    servers_activate_payload(&status, &id)
}

#[tauri::command]
pub fn core_pair_start(
    core: tauri::State<'_, Arc<CoreState>>,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    pair_start_payload(&core, &body.unwrap_or_else(|| json!({})))
}

#[tauri::command]
pub fn core_pair_poll(
    core: tauri::State<'_, Arc<CoreState>>,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    pair_poll_payload(&core, &body.unwrap_or_else(|| json!({})))
}

#[tauri::command]
pub fn core_downloads_list(core: tauri::State<'_, Arc<CoreState>>) -> Value {
    downloads_list_payload(&core)
}

#[tauri::command]
pub fn core_downloads_cancel(
    core: tauri::State<'_, Arc<CoreState>>,
    job_id: String,
) -> Result<Value, CommandError> {
    downloads_cancel_payload(&core, &job_id)
}

#[tauri::command]
pub fn core_downloads_clear(core: tauri::State<'_, Arc<CoreState>>) -> Value {
    downloads_clear_payload(&core)
}

#[tauri::command]
pub fn core_update_get(core: tauri::State<'_, Arc<CoreState>>) -> Value {
    update_get_payload(&core)
}

#[tauri::command]
pub async fn core_update_check(
    core: tauri::State<'_, Arc<CoreState>>,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    let core = core.inner().clone();
    let body = body.unwrap_or_else(|| json!({}));
    tauri::async_runtime::spawn_blocking(move || update_check_payload(&core, &body))
        .await
        .map_err(|error| CommandError::new(500, format!("update check failed: {error}")))
}

#[tauri::command]
pub fn core_update_install(
    app: tauri::AppHandle,
    core: tauri::State<'_, Arc<CoreState>>,
) -> Result<Value, CommandError> {
    update_install_payload(&core, move || app.exit(0))
}

#[tauri::command]
pub fn core_update_dismiss(core: tauri::State<'_, Arc<CoreState>>, version: String) -> Value {
    update_dismiss_payload(&core, &version)
}

#[allow(dead_code)]
pub fn data_dir_for_tests() -> PathBuf {
    crate::domain::paths::data_dir()
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;
    use std::io::{Read, Write};
    use std::net::TcpListener;
    use std::path::Path;
    use std::sync::atomic::{AtomicUsize, Ordering};
    use std::thread;

    #[test]
    fn controllers_payload_reads_the_profile_override_and_start_exits_setting() {
        let dir = temp_dir("controllers");
        let store = ConfigStore::new(Some(dir.join("config.json")));
        let status = StatusService::new(store);
        let payload = controllers_payload(&status, false);
        assert_eq!(payload["override"], json!("auto"));
        assert_eq!(payload["start_exits_game"], json!(true));
        assert!(payload["keyboard"].is_boolean());
        assert_eq!(payload["profiles"].as_array().unwrap().len(), 6);
        status
            .config()
            .update(&json!({"controller": {"profile": "playstation", "start_exits_game": false}}))
            .unwrap();
        let payload = controllers_payload(&status, true);
        assert_eq!(payload["profile"], json!("playstation"));
        assert_eq!(payload["override"], json!("playstation"));
        assert_eq!(payload["start_exits_game"], json!(false));
        assert_eq!(payload["labels"]["accept"], json!("Cross"));
    }

    pub(crate) fn temp_dir(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "rommarcade-commands-test-{name}-{}-{}",
            std::process::id(),
            uuid::Uuid::new_v4().simple()
        ));
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn stub(responses: Vec<(u16, Value)>) -> (String, Arc<AtomicUsize>) {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let hits = Arc::new(AtomicUsize::new(0));
        let counter = hits.clone();
        let queue = Arc::new(Mutex::new(responses));
        thread::spawn(move || {
            for stream in listener.incoming() {
                let Ok(mut stream) = stream else { continue };
                let mut buffer = [0u8; 8192];
                let _ = stream.read(&mut buffer);
                counter.fetch_add(1, Ordering::SeqCst);
                let (status, payload) = {
                    let mut queue = queue.lock().unwrap();
                    if queue.is_empty() {
                        (404, json!({"detail": "not found"}))
                    } else {
                        queue.remove(0)
                    }
                };
                let body = payload.to_string();
                let reason = if status == 200 { "OK" } else { "Status" };
                let response = format!(
                    "HTTP/1.1 {status} {reason}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
                    body.len()
                );
                let _ = stream.write_all(response.as_bytes());
            }
        });
        (format!("http://127.0.0.1:{port}"), hits)
    }

    fn service(dir: &Path, servers: &[(String, Value)]) -> StatusService {
        let store = ConfigStore::new(Some(dir.join("config.json")));
        for (url, auth) in servers {
            store
                .add_server(url, Some(auth), "Test", true, Some("srv1"))
                .unwrap();
        }
        StatusService::new(store)
    }

    #[test]
    fn servers_list_masks_secrets_with_eight_bullets_and_reports_active() {
        let dir = temp_dir("servers");
        let status = service(
            &dir,
            &[(
                "http://127.0.0.1:7676".to_string(),
                json!({"mode": "token", "token": "rmm_supersecret"}),
            )],
        );
        let payload = servers_list_payload(&status);
        assert_eq!(payload["active"], json!("srv1"));
        let server = &payload["servers"][0];
        assert_eq!(server["auth"]["token"], json!("\u{2022}".repeat(8)));
        assert_eq!(server["auth"]["has_secret"], json!(true));
        assert_eq!(server["id"], json!("srv1"));
        assert!(!payload.to_string().contains("rmm_supersecret"));
    }

    #[test]
    fn config_test_uses_the_active_server_auth_when_the_url_matches() {
        let (url, hits) = stub(vec![
            (200, json!({"SYSTEM": {"VERSION": "5.4.0"}})),
            (200, json!({"id": 1, "username": "james", "role": "admin"})),
            (200, json!([{"id": 1}])),
            (200, json!({"SYSTEM": {"VERSION": "5.4.0"}})),
            (200, json!({"id": 1, "username": "james", "role": "admin"})),
            (200, json!([{"id": 1}])),
        ]);
        let dir = temp_dir("test-active");
        let status = service(
            &dir,
            &[(url.clone(), json!({"mode": "token", "token": "rmm_token"}))],
        );
        let payload = config_test_payload(&status, &json!({"url": url})).unwrap();
        assert_eq!(payload["ok"], json!(true));
        assert_eq!(payload["server"]["version"], json!("5.4.0"));
        assert_eq!(payload["server"]["user"]["username"], json!("james"));
        assert_eq!(payload["server"]["platforms"], json!(1));
        assert_eq!(hits.load(Ordering::SeqCst), 3);
        let empty = config_test_payload(&status, &json!({}));
        assert!(empty.is_ok(), "no url falls back to the active server");
    }

    #[test]
    fn config_test_failures_use_the_http_status_contract() {
        let dir = temp_dir("test-errors");
        let status = service(&dir, &[]);
        let missing = config_test_payload(&status, &json!({})).unwrap_err();
        assert_eq!(missing.status, 400);
        assert_eq!(missing.error, "A server URL is required.");
        let (url, _hits) = stub(vec![
            (401, json!({"detail": "bad token"})),
            (401, json!({"detail": "bad token"})),
        ]);
        let status = service(&dir, &[(url, json!({"mode": "token", "token": "rmm_bad"}))]);
        let refused = config_test_payload(&status, &json!({})).unwrap_err();
        assert_eq!(refused.status, 401);
        assert_eq!(refused.romm_status, Some(401));
        assert_eq!(refused.error, "The RomM server refused those credentials.");
    }

    #[test]
    fn adding_removing_and_activating_a_server_masks_and_persists() {
        let dir = temp_dir("server-writes");
        let status = service(&dir, &[]);
        let added = servers_add_payload(
            &status,
            &json!({
                "url": "nas:7676",
                "auth": {"mode": "token", "token": "rmm_secret"},
                "name": "NAS"
            }),
        )
        .unwrap();
        let server = &added["server"];
        assert_eq!(server["auth"]["token"], json!("\u{2022}".repeat(8)));
        assert_eq!(server["auth"]["has_secret"], json!(true));
        assert!(!added.to_string().contains("rmm_secret"));
        let id = server["id"].as_str().unwrap().to_string();
        assert_eq!(servers_list_payload(&status)["active"], json!(id));
        let activated = servers_activate_payload(&status, &id).unwrap();
        assert_eq!(activated["server"]["id"], json!(id));
        assert!(activated["status"].is_object());
        assert_eq!(
            servers_remove_payload(&status, &id).unwrap(),
            json!({"ok": true})
        );
        assert_eq!(servers_list_payload(&status)["servers"], json!([]));
    }

    #[test]
    fn emulation_status_reports_off_unavailable_and_ready() {
        let dir = temp_dir("emulation-status");
        let store = ConfigStore::new(Some(dir.join("config.json")));
        let ready = json!({"available": true, "version": "1.5.8", "native_version": "1.5.8"});
        let payload = emulation_status_payload(&store, &ready);
        assert_eq!(payload["enabled"], json!(true));
        assert_eq!(payload["provider"], json!("emulibrary"));
        assert_eq!(payload["reason"], json!(""));
        let missing =
            json!({"available": false, "error": "native EmuLibrary library was not found"});
        let payload = emulation_status_payload(&store, &missing);
        assert_eq!(payload["provider"], json!("unavailable"));
        assert_eq!(
            payload["reason"],
            json!("native EmuLibrary library was not found")
        );
        store
            .update(&json!({"emulation": {"enabled": false}}))
            .unwrap();
        let payload = emulation_status_payload(&store, &ready);
        assert_eq!(payload["enabled"], json!(false));
        assert_eq!(payload["provider"], json!("off"));
        assert_eq!(payload["reason"], json!("Emulator management is off."));
    }

    #[test]
    fn emulation_launch_plan_validates_its_query() {
        let dir = temp_dir("launch-plan-query");
        let store = ConfigStore::new(Some(dir.join("config.json")));
        let missing =
            emulation_launch_plan_from(&NativeService::new(), &store, &json!({"platform": "nes"}))
                .unwrap_err();
        assert_eq!(missing.status, 400);
        assert_eq!(missing.error, "platform and rom_path are required.");
        store
            .update(&json!({"emulation": {"enabled": false}}))
            .unwrap();
        let off = emulation_launch_plan_from(
            &NativeService::new(),
            &store,
            &json!({"platform": "nes", "rom_path": "/tmp/Nope.nes"}),
        )
        .unwrap_err();
        assert_eq!(off.status, 409);
        assert_eq!(
            off.error,
            "Emulator management is turned off. Turn it back on in Settings, Emulators."
        );
    }

    #[test]
    fn a_launch_plan_keeps_the_android_content_uri() {
        let uri = "content://com.rommarcade.app.fileprovider/my_images/RomMArcade/roms/gc/game.iso";
        let payload = launch_plan_payload("gc", "/storage/emulated/0/game.iso", "dolphin", "", uri);
        assert_eq!(payload["rom_uri"], json!(uri));
        assert_eq!(payload["emulator"], json!("dolphin"));
        assert!(payload.get("core").is_none());

        let fallback = launch_plan_fallback(&payload);
        assert_eq!(fallback["rom_uri"], json!(uri));
        assert_eq!(fallback["platform"], json!("gc"));
        assert_eq!(fallback["rom_path"], json!("/storage/emulated/0/game.iso"));
        assert!(fallback.get("emulator").is_none());

        let desktop = launch_plan_payload("gc", "/home/james/game.iso", "", "", "");
        assert!(desktop.get("rom_uri").is_none());
        assert!(desktop.get("emulator").is_none());
    }

    #[test]
    fn a_missing_native_platform_is_a_404_with_the_python_error_shape() {
        let error = launch_plan_error(EmuLibraryError {
            message: "unknown platform nope".to_string(),
            code: Some("PLATFORM_NOT_FOUND".to_string()),
            remediation: None,
        });
        assert_eq!(error.status, 404);
        assert_eq!(error.error, "unknown platform nope");
        assert_eq!(error.extra.get("code"), Some(&json!("PLATFORM_NOT_FOUND")));
        assert_eq!(error.extra.get("details"), Some(&json!({})));
        assert_eq!(error.extra.get("remediation"), Some(&Value::Null));
    }

    #[test]
    fn emulation_layout_refuses_when_the_switch_is_off() {
        let dir = temp_dir("emulation-layout-off");
        let store = ConfigStore::new(Some(dir.join("config.json")));
        store
            .update(&json!({"emulation": {"enabled": false}}))
            .unwrap();
        let error = emulation_layout_from(&NativeService::new(), &store).unwrap_err();
        assert_eq!(error.status, 409);
        assert_eq!(
            error.error,
            "Emulator management is turned off. Turn it back on in Settings, Emulators."
        );
        let error =
            emulation_layout_set_from(&NativeService::new(), &store, &json!({})).unwrap_err();
        assert_eq!(error.status, 409);
        assert_eq!(
            error.error,
            "Emulator management is turned off. Turn it back on in Settings, Emulators."
        );
    }

    #[test]
    fn notes_payload_marks_the_users_notes_and_sorts_newest_first() {
        let me = json!({"id": 1, "username": "james"});
        let rows = [
            json!({
                "id": 7, "title": "Where I left off", "content": "Chapter 4.",
                "is_public": false, "tags": ["progress"], "user_id": 1,
                "username": "james", "created_at": "2026-11-01T10:00:00Z",
                "updated_at": "2026-12-01T09:30:00Z"
            }),
            json!({
                "id": 3, "title": "older", "content": "", "user_id": 2,
                "username": "amy", "created_at": "2026-01-01T00:00:00Z",
                "updated_at": ""
            }),
        ];
        let data = notes_payload(404, &rows, &me, None);
        assert_eq!(data["count"], json!(2));
        assert_eq!(data["user"], json!({"id": 1, "username": "james"}));
        assert_eq!(data["can_write"], Value::Null);
        assert_eq!(data["notes"][0]["title"], json!("Where I left off"));
        assert_eq!(data["notes"][0]["mine"], json!(true));
        assert_eq!(data["notes"][1]["title"], json!("older"));
        assert_eq!(data["notes"][1]["mine"], json!(false));
        let denied = notes_payload(404, &rows, &me, Some(false));
        assert_eq!(denied["can_write"], json!(false));
        assert!(denied["reason"]
            .as_str()
            .unwrap()
            .contains("roms.user.write"));
    }

    #[test]
    fn note_input_validates_title_content_and_tags() {
        let error = note_input(&json!({"title": "   ", "content": "x"}), None).unwrap_err();
        assert_eq!(error.status, 400);
        assert_eq!(error.error, "Give the note a title.");
        let error = note_input(&json!({"title": "x".repeat(201)}), None).unwrap_err();
        assert_eq!(error.error, "Keep the note title under 200 characters.");
        let error =
            note_input(&json!({"title": "ok", "content": "x".repeat(20001)}), None).unwrap_err();
        assert_eq!(
            error.error,
            "That note is too long for RomM (20,000 characters)."
        );
        let parsed = note_input(
            &json!({"title": " Hi ", "content": "Body", "tags": [" progress ", ""], "is_public": true,
                    "note_id": "5"}),
            None,
        )
        .unwrap();
        assert_eq!(parsed.title, "Hi");
        assert_eq!(parsed.note_id, 5);
        assert_eq!(parsed.tags, vec!["progress".to_string()]);
        assert!(parsed.is_public);
    }

    #[test]
    fn earned_achievements_reads_both_progression_shapes() {
        let progression = json!({"total": 1, "results": [{
            "rom_ra_id": 77,
            "earned_achievements": [
                {"ra_id": 5, "date": "2026-01-02", "date_hardcore": ""},
                {"ra_id": "9", "date": "2026-02-03", "date_hardcore": "2026-02-04"}
            ]
        }]});
        let earned = earned_achievements(Some(&progression), 77);
        assert_eq!(earned.len(), 2);
        assert_eq!(earned[&9]["date"], json!("2026-02-03"));
        let mapped =
            json!({"results": {"88": {"rom_ra_id": 88, "earned_achievements": [{"ra_id": 1}]}}});
        assert_eq!(earned_achievements(Some(&mapped), 88).len(), 1);
        assert!(earned_achievements(Some(&progression), 12).is_empty());
    }

    #[test]
    fn rom_achievements_payload_counts_and_badge_links() {
        let rom = json!({
            "id": 404, "ra_id": 77,
            "merged_ra_metadata": {"achievements": [
                {"ra_id": 5, "title": "First", "description": "d", "points": 10,
                 "num_awarded": 100, "num_awarded_hardcore": 20, "badge_path": "/b/5.png",
                 "type": "progression"},
                {"ra_id": 6, "title": "Second", "points": 5, "badge_url": "https://x/6.png",
                 "badge_url_lock": "https://x/6-lock.png", "type": "win_condition"}
            ]}
        });
        let me = json!({"ra_username": "james", "ra_progression": {"results": [{
            "rom_ra_id": 77, "earned_achievements": [{"ra_id": 5, "date": "2026-01-02"}]
        }]}});
        let data = rom_achievements_payload(404, &rom, &me);
        assert_eq!(data["linked"], json!(true));
        assert_eq!(data["count"], json!(2));
        assert_eq!(data["earned"], json!(1));
        assert_eq!(data["locked"], json!(1));
        assert_eq!(data["points"], json!(15));
        assert_eq!(data["points_earned"], json!(10));
        assert_eq!(
            data["types"],
            json!({"progression": 1, "missable": 0, "win_condition": 1})
        );
        assert_eq!(data["achievements"][0]["badge"], json!("/api/badge/404/5"));
        assert_eq!(data["achievements"][0]["earned"], json!("2026-01-02"));
        assert_eq!(
            data["achievements"][1]["badge_lock"],
            json!("/api/badge/404/6?lock=1")
        );
    }

    #[test]
    fn achievements_overview_totals_and_sort_order() {
        let library = [
            json!({"id": 2, "name": "Zelda", "ra_id": 77, "path_cover_large": "/c.jpg",
            "merged_ra_metadata": {"achievements": [
                {"ra_id": 5, "points": 10}, {"ra_id": 6, "points": 5}
            ]}}),
            json!({"id": 1, "name": "Alpha", "ra_id": 12,
                   "merged_ra_metadata": {"achievements": [{"ra_id": 1, "points": 20}]}}),
            json!({"id": 3, "name": "No RA"}),
        ];
        let me = json!({"ra_username": "james", "ra_progression": {"results": [
            {"rom_ra_id": 77, "num_awarded": 1, "num_awarded_hardcore": 0,
             "most_recent_awarded_date": "2026-01-02",
             "earned_achievements": [{"ra_id": 5}]},
            {"rom_ra_id": 12, "num_awarded": 0, "earned_achievements": []}
        ]}});
        let data = achievements_overview_payload(&library, &me);
        let games = data["games"].as_array().unwrap();
        assert_eq!(games.len(), 2);
        assert_eq!(games[0]["id"], json!(2));
        assert_eq!(games[0]["percent"], json!(50));
        assert_eq!(games[0]["points_earned"], json!(10));
        assert_eq!(games[1]["id"], json!(1));
        assert_eq!(data["totals"]["games"], json!(2));
        assert_eq!(data["totals"]["played"], json!(1));
        assert_eq!(data["totals"]["earned"], json!(1));
        assert_eq!(data["totals"]["total"], json!(3));
        assert_eq!(data["totals"]["percent"], json!(33));
    }

    #[test]
    fn visibility_sets_read_hidden_platforms_and_lock_allowlist() {
        let dir = temp_dir("visibility-sets");
        let store = ConfigStore::new(Some(dir.join("config.json")));
        let (hidden, allow) = visibility_sets(&store);
        assert!(hidden.is_empty() && allow.is_empty());
        store
            .update(&json!({"platforms": {"hidden": ["Arcade", "PS2"]},
                            "lock": {"enabled": true, "platforms": ["NES"]}}))
            .unwrap();
        let (hidden, allow) = visibility_sets(&store);
        assert!(hidden.contains("arcade") && hidden.contains("ps2"));
        assert!(allow.contains("nes") && allow.len() == 1);
    }

    #[test]
    fn genres_payload_matches_the_facet_contract() {
        let items = vec![
            json!({"id": 1, "platform_id": 1, "metadatum": {"genres": [{"name": "Action"}, {"name": "rpg"}]}}),
            json!({"id": 2, "platform_id": 1, "metadatum": {"genres": [{"name": "action"}]}}),
        ];
        let data = crate::domain::library::genres_payload(&items);
        assert_eq!(data["total"], json!(2));
        assert_eq!(data["genres"][0], json!({"name": "Action", "count": 2}));
        assert_eq!(data["genres"][1], json!({"name": "rpg", "count": 1}));
    }

    #[test]
    fn favorite_selection_matches_the_owner_or_the_only_candidate() {
        let rows = [
            json!({"id": 1, "name": "Favorites", "is_favorite": true, "user_id": 9,
                   "owner_username": "someone", "rom_count": 2, "rom_ids": [10, 11]}),
            json!({"id": 2, "name": "Favorites", "is_favorite": true, "user_id": 1,
                   "owner_username": "james", "rom_count": 5, "rom_ids": [10, 11, 12]}),
            json!({"id": 3, "name": "Other", "is_favorite": false, "user_id": 1}),
        ];
        let data = favorite_selection(&rows, &json!({"id": 1, "username": "james"}), true);
        assert_eq!(data["id"], json!(2));
        assert_eq!(data["count"], json!(5));
        assert_eq!(data["ids"], json!([10, 11, 12]));
        assert_eq!(data["can_write"], json!(true));
        let only = favorite_selection(&rows[..1], &json!({}), false);
        assert_eq!(only["id"], json!(1));
        assert_eq!(only["name"], json!("Favorites"));
        assert_eq!(only["can_write"], json!(false));
        let none = favorite_selection(&rows[2..], &json!({}), true);
        assert_eq!(
            none,
            json!({"id": 0, "name": "", "count": 0, "ids": [], "can_write": true})
        );
    }

    #[test]
    fn platform_choice_trims_supported_rows_like_python() {
        let row = platform_choice(&json!({
            "fs_slug": "  snes ", "slug": "snes", "name": "Nintendo SNES",
            "display_name": "", "family_name": "Nintendo", "category": "Console",
            "generation": 4, "url_logo": "/logo.png", "extra": "dropped"
        }));
        assert_eq!(
            row,
            json!({
                "fs_slug": "snes", "slug": "snes", "name": "Nintendo SNES",
                "display_name": "Nintendo SNES", "family_name": "Nintendo",
                "category": "Console", "generation": 4, "url_logo": "/logo.png"
            })
        );
    }

    #[test]
    fn playtime_payloads_wrap_the_state_store_summaries() {
        let dir = temp_dir("playtime-payload");
        let state = Arc::new(crate::domain::state::StateStore::new(Some(
            dir.join("state.json"),
        )));
        let core = CoreState {
            status: Arc::new(StatusService::new(ConfigStore::new(Some(
                dir.join("config.json"),
            )))),
            state: state.clone(),
            downloads: DownloadManager::new(state.clone(), None, None, 2),
            updates: Arc::new(UpdateService::new(
                None,
                "0.21.26",
                "",
                "windows",
                "",
                "",
                dir.join("update-state.json"),
            )),
            pairings: Mutex::new(HashMap::new()),
            device_identifier: "rommarcade-test".to_string(),
            native: NativeService::new(),
            notes: Mutex::new(NotesState::default()),
            deeplinks: Mutex::new(None),
            operator: OperatorLock::new(),
            cache_dir: dir.join("cache"),
            music: Default::default(),
            player: Default::default(),
            shelf: Default::default(),
            emulation: super::super::emulation::EmulationState::new(&dir),
            platforms: Default::default(),
            uploads: Default::default(),
            search: Default::default(),
            saves: crate::commands::saves::SaveState::new(&dir),
            play: crate::commands::play::PlayState::new(&dir),
            requests: Default::default(),
            pads: Default::default(),
            facts: Default::default(),
        };
        let empty = rom_playtime_payload(&core, 404);
        assert_eq!(empty["playtime"]["rom_id"], json!(404));
        assert_eq!(empty["playtime"]["sessions"], json!(0));
        let reset = rom_playtime_reset_payload(&core, 404);
        assert_eq!(reset["playtime"]["rom_id"], json!(404));
    }

    #[test]
    fn log_tail_returns_the_last_lines_and_survives_a_missing_file() {
        let dir = temp_dir("log-tail");
        let path = dir.join("rommarcade.log");
        std::fs::write(&path, "one\ntwo\nthree\nfour\n").unwrap();
        assert_eq!(
            log_tail_payload(&path, 2),
            json!({"lines": ["three", "four"]})
        );
        assert_eq!(
            log_tail_payload(&dir.join("missing.log"), 5),
            json!({"lines": []})
        );
    }

    #[test]
    fn downloads_payloads_wrap_jobs_and_report_missing_cancel() {
        let dir = temp_dir("downloads");
        let state = Arc::new(StateStore::new(Some(dir.join("state.json"))));
        let manager = DownloadManager::new(state, None, None, 2);
        let status = Arc::new(StatusService::new(ConfigStore::new(Some(
            dir.join("config.json"),
        ))));
        let updates = Arc::new(UpdateService::new(
            Some("http://127.0.0.1:1/never".to_string()),
            "0.21.20",
            "",
            "source",
            "",
            "",
            dir.join("update-state.json"),
        ));
        let core = CoreState {
            status,
            state: Arc::new(StateStore::new(Some(dir.join("state.json")))),
            downloads: manager,
            updates,
            pairings: Mutex::new(HashMap::new()),
            device_identifier: "rommarcade-test".to_string(),
            native: NativeService::new(),
            notes: Mutex::new(NotesState::default()),
            deeplinks: Mutex::new(None),
            operator: OperatorLock::new(),
            cache_dir: dir.join("cache"),
            music: Default::default(),
            player: Default::default(),
            shelf: Default::default(),
            emulation: super::super::emulation::EmulationState::new(&dir),
            platforms: Default::default(),
            uploads: Default::default(),
            search: Default::default(),
            saves: crate::commands::saves::SaveState::new(&dir),
            play: crate::commands::play::PlayState::new(&dir),
            requests: Default::default(),
            pads: Default::default(),
            facts: Default::default(),
        };
        assert_eq!(downloads_list_payload(&core), json!({"downloads": []}));
        let missing = downloads_cancel_payload(&core, "nope").unwrap_err();
        assert_eq!(missing.status, 404);
        assert_eq!(downloads_clear_payload(&core)["cleared"], json!(0));
        assert_eq!(
            update_get_payload(&core)["update"]["current"],
            json!("0.21.20")
        );
    }

    /// Like `stub`, but records each request as `METHOD target body` so a test
    /// can assert what was sent, not only how many calls happened.
    pub(crate) fn stub_log(responses: Vec<(u16, Value)>) -> (String, Arc<Mutex<Vec<String>>>) {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let seen: Arc<Mutex<Vec<String>>> = Arc::new(Mutex::new(Vec::new()));
        let log = seen.clone();
        let queue = Arc::new(Mutex::new(responses));
        thread::spawn(move || {
            for stream in listener.incoming() {
                let Ok(mut stream) = stream else { continue };
                let mut buffer = Vec::new();
                let mut temp = [0u8; 4096];
                let end = loop {
                    let n = stream.read(&mut temp).unwrap_or(0);
                    if n == 0 {
                        break None;
                    }
                    buffer.extend_from_slice(&temp[..n]);
                    if let Some(pos) = buffer.windows(4).position(|w| w == b"\r\n\r\n") {
                        break Some(pos);
                    }
                };
                let Some(end) = end else { continue };
                let head = String::from_utf8_lossy(&buffer[..end]).to_string();
                let mut length = 0usize;
                for line in head.lines().skip(1) {
                    if let Some((name, value)) = line.split_once(':') {
                        if name.trim().eq_ignore_ascii_case("content-length") {
                            length = value.trim().parse().unwrap_or(0);
                        }
                    }
                }
                let mut body = buffer[end + 4..].to_vec();
                while body.len() < length {
                    let n = stream.read(&mut temp).unwrap_or(0);
                    if n == 0 {
                        break;
                    }
                    body.extend_from_slice(&temp[..n]);
                }
                let first = head.lines().next().unwrap_or("").to_string();
                let mut parts = first.split(' ');
                let method = parts.next().unwrap_or("");
                let target = parts.next().unwrap_or("");
                log.lock().unwrap().push(format!(
                    "{method} {target} {}",
                    String::from_utf8_lossy(&body)
                ));
                let (status, payload) = {
                    let mut queue = queue.lock().unwrap();
                    if queue.is_empty() {
                        (404, json!({"detail": "not found"}))
                    } else {
                        queue.remove(0)
                    }
                };
                let body = payload.to_string();
                let reason = if status == 200 { "OK" } else { "Status" };
                let response = format!(
                    "HTTP/1.1 {status} {reason}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
                    body.len()
                );
                let _ = stream.write_all(response.as_bytes());
                let _ = stream.flush();
            }
        });
        (format!("http://127.0.0.1:{port}"), seen)
    }

    #[test]
    fn only_a_server_at_home_needs_the_local_network() {
        for url in [
            "http://192.168.1.5:7676",
            "http://nas:8080",
            "https://romm.lan",
        ] {
            assert!(is_home_address(url), "{url}");
        }
        for url in [
            "https://romm.example.com",
            "http://127.0.0.1:1",
            "http://8.8.8.8",
        ] {
            assert!(!is_home_address(url), "{url}");
        }
    }

    pub(crate) fn core_for(dir: &Path, url: &str) -> CoreState {
        let store = ConfigStore::new(Some(dir.join("config.json")));
        store
            .add_server(
                url,
                Some(&json!({"mode": "token", "token": "rmm_token"})),
                "Test",
                true,
                Some("srv1"),
            )
            .unwrap();
        let state = Arc::new(crate::domain::state::StateStore::new(Some(
            dir.join("state.json"),
        )));
        CoreState {
            status: Arc::new(StatusService::new(store)),
            state: state.clone(),
            downloads: DownloadManager::new(state.clone(), None, None, 2),
            updates: Arc::new(UpdateService::new(
                None,
                "0.21.26",
                "",
                "windows",
                "",
                "",
                dir.join("update-state.json"),
            )),
            pairings: Mutex::new(HashMap::new()),
            device_identifier: "rommarcade-test".to_string(),
            native: NativeService::new(),
            notes: Mutex::new(NotesState::default()),
            deeplinks: Mutex::new(None),
            operator: OperatorLock::new(),
            cache_dir: dir.join("cache"),
            music: Default::default(),
            player: Default::default(),
            shelf: Default::default(),
            emulation: super::super::emulation::EmulationState::new(dir),
            platforms: Default::default(),
            uploads: Default::default(),
            search: Default::default(),
            saves: crate::commands::saves::SaveState::new(dir),
            play: crate::commands::play::PlayState::new(dir),
            requests: Default::default(),
            pads: Default::default(),
            facts: Default::default(),
        }
    }

    #[test]
    fn a_locked_cabinet_refuses_writes_and_still_reads_and_plays() {
        let dir = temp_dir("operator-gate");
        let core = core_for(&dir, "http://127.0.0.1:1");
        let gate = crate::commands::lock::gate;
        assert!(gate(&core, "core_servers_remove").is_ok());
        let pin = json!("4821");
        core.operator.enable(core.status.config(), &pin).unwrap();
        for write in [
            "core_servers_remove",
            "core_rom_file_delete",
            "core_new",
            // Every setting, themes included, goes through these.
            "core_config_save",
            "core_theme_install",
            "core_theme_remove",
        ] {
            assert_eq!(gate(&core, write).unwrap_err().status, 403, "{write}");
        }
        for open in ["core_installs", "core_deeplink_push", "core_lock_unlock"] {
            assert!(gate(&core, open).is_ok(), "{open}");
        }
        core.operator.unlock(core.status.config(), &pin).unwrap();
        assert!(gate(&core, "core_servers_remove").is_ok());
        core.operator.relock(core.status.config());
        assert!(gate(&core, "core_servers_remove").is_err());
    }

    #[test]
    fn collection_row_matches_the_python_shape() {
        let plain = json!({
            "id": 4, "name": "Driving games", "description": "Arcade racers",
            "rom_ids": [404, 409, 416], "rom_count": 3,
            "path_cover_small": "/assets/romm/resources/collections/4/cover/small.png",
            "path_covers_small": ["/assets/a.png", "/assets/b.png", "/assets/c.png"],
            "is_public": false, "is_favorite": false, "is_virtual": false, "is_smart": false,
            "owner_username": "james", "created_at": "2026-11-01T10:00:00Z",
            "updated_at": "2026-11-20T10:00:00Z"
        });
        let row = collection_row(&plain, false, false);
        assert_eq!(row["id"], json!(4));
        assert_eq!(row["name"], json!("Driving games"));
        assert_eq!(row["count"], json!(3));
        assert_eq!(row["cover"], json!("/api/collections/4/cover?smart=0"));
        assert_eq!(
            row["covers"][0],
            json!("/api/collections/4/cover/0?smart=0")
        );
        assert_eq!(row["rom_ids"], json!([404, 409, 416]));
        assert_eq!(row["is_play_next"], json!(false));
        assert_eq!(row["owner"], json!("james"));
        assert!(
            row.get("path_cover_small").is_none(),
            "RomM's own paths stay server-side"
        );

        let smart = json!({
            "id": 7, "name": "Three players", "description": "",
            "rom_ids": [404], "rom_count": 1, "is_smart": true,
            "path_covers_small": ["/assets/a.png", "/assets/b.png"]
        });
        let row = collection_row(&smart, true, false);
        assert_eq!(row["is_smart"], json!(true));
        assert_eq!(
            row["cover"],
            json!(""),
            "no cover of its own, so the collage is used"
        );
        assert_eq!(
            row["covers"][0],
            json!("/api/collections/7/cover/0?smart=1")
        );
        assert_eq!(row["count"], json!(1));

        let queue = json!({"id": 5, "name": "Play Next", "rom_ids": [1]});
        assert_eq!(
            collection_row(&queue, false, false)["is_play_next"],
            json!(true)
        );
        assert_eq!(
            collection_row(&queue, true, false)["is_play_next"],
            json!(false)
        );

        let virt_id = "eyJuYW1lIjogIkRvbmtleSBLb25nIENvdW50cnkifQ==";
        let virt = json!({
            "id": virt_id, "name": "Donkey Kong Country", "description": "Games in this franchise",
            "rom_ids": [404, 500], "type": "collection",
            "path_covers_small": ["/assets/a.png", "/assets/b.png"],
            "path_cover_large": "/assets/romm/resources/virtual/cover/big.png",
            "is_public": true, "is_virtual": true
        });
        let row = collection_row(&virt, false, true);
        assert_eq!(row["id"], json!(virt_id), "RomM's string id is kept as-is");
        assert_eq!(row["count"], json!(2), "no rom_count, so rom_ids decide");
        assert_eq!(row["is_virtual"], json!(true));
        assert_eq!(row["is_smart"], json!(false));
        assert!(row["cover"]
            .as_str()
            .unwrap()
            .starts_with("/api/collections/virtual/cover?id="));
        assert!(row["covers"][0].as_str().unwrap().contains("index=0"));
        assert!(row["covers"][1].as_str().unwrap().contains("index=1"));
        assert!(row["covers"][0]
            .as_str()
            .unwrap()
            .contains("type=collection"));
    }

    #[test]
    fn collections_snapshot_caches_and_marks_a_forbidden_token() {
        let dir = temp_dir("collections-snapshot");
        let rows = json!([{
            "id": 4, "name": "Driving games", "description": "Arcade racers",
            "rom_ids": [404, 409, 416], "rom_count": 3,
            "path_cover_small": "/assets/cover.png", "is_favorite": false,
            "owner_username": "james"
        }]);
        let smart = json!([{
            "id": 7, "name": "Three players", "rom_ids": [404],
            "path_covers_small": ["/a.png"]
        }]);
        let (url, hits) = stub(vec![(200, rows), (200, smart)]);
        let core = core_for(&dir, &url);
        let data = collections_from(&core, true).unwrap();
        assert_eq!(data["can_write"], json!(true));
        assert_eq!(data["reason"], json!(""));
        assert_eq!(data["count"], json!(2));
        assert_eq!(data["collections"][0]["name"], json!("Driving games"));
        assert_eq!(data["collections"][1]["is_smart"], json!(true));
        assert_eq!(hits.load(Ordering::SeqCst), 2);
        let cached = collections_from(&core, false).unwrap();
        assert_eq!(cached, data);
        assert_eq!(
            hits.load(Ordering::SeqCst),
            2,
            "second read is served from the 40 s cache"
        );
        let got = collection_get_from(&core, 4).unwrap();
        assert_eq!(got["collection"]["id"], json!(4));
        let missing = collection_get_from(&core, 99).unwrap_err();
        assert_eq!(missing.status, 404);
        assert_eq!(missing.error, "No such collection.");
        assert_eq!(
            hits.load(Ordering::SeqCst),
            2,
            "the single read uses the snapshot"
        );

        let (denied_url, denied_hits) = stub(vec![(403, json!({"detail": "no scope"}))]);
        let denied = core_for(&temp_dir("collections-denied"), &denied_url);
        let data = collections_from(&denied, true).unwrap();
        assert_eq!(data["can_write"], json!(false));
        assert_eq!(data["collections"], json!([]));
        assert!(data["reason"]
            .as_str()
            .unwrap()
            .contains("Pair RomMArcade again"));
        assert_eq!(
            denied_hits.load(Ordering::SeqCst),
            1,
            "a forbidden token does not ask for smart rows"
        );
    }

    #[test]
    fn collection_create_requires_a_name_and_adds_its_roms() {
        let core = core_for(&temp_dir("collection-create"), "http://127.0.0.1:1");
        let blank = collection_create_from(&core, &json!({"name": "   "})).unwrap_err();
        assert_eq!(blank.status, 400);
        assert_eq!(blank.error, "A collection needs a name.");

        let created = json!({
            "id": 9, "name": "Racers", "description": "", "rom_ids": [], "rom_count": 0
        });
        let added = json!({
            "id": 9, "name": "Racers", "description": "", "rom_ids": [404, 409], "rom_count": 2
        });
        let (url, seen) = stub_log(vec![(200, created), (200, added)]);
        let core = core_for(&temp_dir("collection-create-wire"), &url);
        let out = collection_create_from(&core, &json!({"name": "Racers", "rom_ids": [404, 409]}))
            .unwrap();
        assert_eq!(out["collection"]["name"], json!("Racers"));
        assert_eq!(out["collection"]["count"], json!(2));
        let seen = seen.lock().unwrap();
        assert_eq!(seen.len(), 2, "create, then add the named roms");
        assert!(
            seen[0].starts_with("POST /api/collections?is_public=false&is_favorite=false "),
            "{}",
            seen[0]
        );
        assert!(
            seen[1].starts_with("POST /api/collections/9/roms "),
            "{}",
            seen[1]
        );
        assert!(seen[1].ends_with(r#"{"rom_ids":[404,409]}"#), "{}", seen[1]);
    }

    #[test]
    fn collection_update_sends_the_membership_it_keeps() {
        let dir = temp_dir("collection-update");
        let rows = json!([{
            "id": 4, "name": "Driving games", "description": "Arcade racers",
            "rom_ids": [404, 409, 416], "rom_count": 3
        }]);
        let updated = json!({
            "id": 4, "name": "Racers", "description": "Arcade racers",
            "rom_ids": [404, 409, 416], "rom_count": 3
        });
        let (url, seen) = stub_log(vec![(200, rows), (200, json!([])), (200, updated)]);
        let core = core_for(&dir, &url);
        let out = collection_update_from(&core, 4, &json!({"name": "Racers"})).unwrap();
        assert_eq!(out["collection"]["name"], json!("Racers"));
        let seen = seen.lock().unwrap();
        assert_eq!(seen.len(), 3, "snapshot, smart rows, then the PUT");
        let put = &seen[2];
        assert!(put.starts_with("PUT /api/collections/4 "), "{put}");
        assert!(
            put.contains("name=\"name\"\r\n\r\nRacers"),
            "name is sent as a form field: {put}"
        );
        assert!(
            put.contains("[404,409,416]"),
            "rom_ids go back so a rename keeps the games: {put}"
        );
        assert!(
            !put.contains("name=\"description\""),
            "an omitted description is not sent: {put}"
        );

        let explicit = json!({"id": 4, "name": "Driving games", "rom_ids": [404], "rom_count": 1});
        let (url, seen) = stub_log(vec![(200, explicit)]);
        let core = core_for(&temp_dir("collection-update-explicit"), &url);
        let out = collection_update_from(&core, 4, &json!({"rom_ids": [404]})).unwrap();
        assert_eq!(out["collection"]["rom_ids"], json!([404]));
        let seen = seen.lock().unwrap();
        assert_eq!(
            seen.len(),
            1,
            "an explicit membership needs no snapshot read"
        );
        assert!(seen[0].contains("[404]"), "{}", seen[0]);
        assert!(!seen[0].contains("name=\"name\""), "{}", seen[0]);
    }

    #[test]
    fn collection_membership_adds_removes_and_validates_games() {
        let core = core_for(&temp_dir("collection-roms"), "http://127.0.0.1:1");
        let empty =
            collection_membership_from(&core, 4, &json!({"rom_ids": []}), true).unwrap_err();
        assert_eq!(empty.status, 400);
        assert_eq!(empty.error, "No games were named.");

        let rows = json!([{
            "id": 4, "name": "Driving games", "rom_ids": [404, 409, 416, 500], "rom_count": 4
        }]);
        let (url, seen) = stub_log(vec![(200, json!({})), (200, rows)]);
        let core = core_for(&temp_dir("collection-roms-add"), &url);
        let out =
            collection_membership_from(&core, 4, &json!({"rom_ids": [500, 0]}), true).unwrap();
        assert_eq!(out["collection"]["count"], json!(4));
        let seen = seen.lock().unwrap();
        assert_eq!(seen.len(), 2);
        assert!(
            seen[0].starts_with("POST /api/collections/4/roms "),
            "{}",
            seen[0]
        );
        assert!(
            seen[0].ends_with(r#"{"rom_ids":[500]}"#),
            "non-positive ids are dropped: {}",
            seen[0]
        );

        let after = json!([{
            "id": 4, "name": "Driving games", "rom_ids": [404, 409], "rom_count": 2
        }]);
        let (url, seen) = stub_log(vec![(200, json!({})), (200, after)]);
        let core = core_for(&temp_dir("collection-roms-remove"), &url);
        let out = collection_membership_from(&core, 4, &json!({"rom_ids": [416]}), false).unwrap();
        assert_eq!(out["collection"]["count"], json!(2));
        let seen = seen.lock().unwrap();
        assert!(
            seen[0].starts_with("DELETE /api/collections/4/roms "),
            "{}",
            seen[0]
        );
        assert!(seen[0].ends_with(r#"{"rom_ids":[416]}"#), "{}", seen[0]);
    }

    #[test]
    fn collection_delete_reports_the_id_and_forgets_the_cache() {
        let dir = temp_dir("collection-delete");
        let (url, seen) = stub_log(vec![
            (200, json!([])),
            (200, json!([])),
            (200, json!({})),
            (
                200,
                json!([{"id": 4, "name": "Driving games", "rom_ids": [1]}]),
            ),
        ]);
        let core = core_for(&dir, &url);
        collections_from(&core, false).unwrap();
        let out = collection_delete_from(&core, 4).unwrap();
        assert_eq!(out, json!({"deleted": 4}));
        let after = collections_from(&core, false).unwrap();
        assert_eq!(
            after["count"],
            json!(1),
            "a write drops the cached snapshot"
        );
        let seen = seen.lock().unwrap();
        assert!(
            seen[2].starts_with("DELETE /api/collections/4 "),
            "{}",
            seen[2]
        );
    }

    #[test]
    fn virtual_collections_read_a_kind_and_fall_back_when_the_server_cannot_answer() {
        let virt_id = "eyJuYW1lIjogIkRvbmtleSBLb25nIENvdW50cnkifQ==";
        let rows = json!([{
            "id": virt_id, "name": "Donkey Kong Country", "description": "Games in this franchise",
            "rom_ids": [404, 500], "type": "collection", "path_covers_small": ["/a.png"],
            "path_cover_large": "/assets/virtual/big.png", "is_public": true, "is_virtual": true
        }]);
        let (url, seen) = stub_log(vec![(200, rows), (422, json!({"detail": "no virtual"}))]);
        let core = core_for(&temp_dir("virtual-collections"), &url);
        let data = virtual_collections_from(&core, "genre").unwrap();
        assert_eq!(data["type"], json!("genre"));
        assert!(data["types"].as_array().unwrap().contains(&json!("all")));
        assert_eq!(data["count"], json!(1));
        assert_eq!(data["collections"][0]["name"], json!("Donkey Kong Country"));
        assert_eq!(data["collections"][0]["is_virtual"], json!(true));
        assert!(data["collections"][0]["cover"]
            .as_str()
            .unwrap()
            .starts_with("/api/collections/virtual/cover?id="));
        {
            let seen = seen.lock().unwrap();
            assert!(
                seen[0].starts_with("GET /api/collections/virtual?type=genre "),
                "{}",
                seen[0]
            );
        }
        let old = core_for(&temp_dir("virtual-old"), &url);
        let empty = virtual_collections_from(&old, "genre").unwrap();
        assert_eq!(empty["collections"], json!([]));
        assert_eq!(empty["type"], json!("genre"));

        let (fallback_url, fallback_seen) = stub_log(vec![(200, json!([]))]);
        let fallback = core_for(&temp_dir("virtual-fallback"), &fallback_url);
        let data = virtual_collections_from(&fallback, "nonsense").unwrap();
        assert_eq!(data["type"], json!("collection"));
        assert!(fallback_seen.lock().unwrap()[0].contains("type=collection"));
    }

    fn play_next_row(id: i64, owner: &str, user_id: i64, rom_ids: &[i64]) -> Value {
        json!({
            "id": id, "name": "Play Next", "description": "Queued from RomMArcade",
            "rom_ids": rom_ids, "rom_count": rom_ids.len(),
            "is_public": false, "is_favorite": false, "is_virtual": false, "is_smart": false,
            "owner_username": owner, "user_id": user_id,
            "created_at": "2026-12-01T10:00:00Z", "updated_at": "2026-12-02T10:00:00Z"
        })
    }

    #[test]
    fn play_next_reads_the_callers_queue_and_ignores_other_accounts() {
        let me = json!({"id": 7, "username": "james"});
        let (url, _) = stub_log(vec![(200, json!([])), (200, json!([])), (200, me.clone())]);
        let core = core_for(&temp_dir("play-next-empty"), &url);
        let data = play_next_from(&core, true).unwrap();
        assert_eq!(
            data,
            json!({"id": 0, "name": "Play Next", "count": 0, "ids": [], "can_write": true})
        );

        let other = play_next_row(13, "someone", 99, &[404]);
        let (url, _) = stub_log(vec![
            (200, json!([other])),
            (200, json!([])),
            (200, me.clone()),
        ]);
        let core = core_for(&temp_dir("play-next-other"), &url);
        let data = play_next_from(&core, true).unwrap();
        assert_eq!(
            data["id"],
            json!(0),
            "another account's queue is not this one"
        );

        let mine = play_next_row(12, "james", 7, &[404]);
        let other = play_next_row(13, "someone", 99, &[409]);
        let (url, _) = stub_log(vec![
            (200, json!([other, mine])),
            (200, json!([])),
            (200, me),
        ]);
        let core = core_for(&temp_dir("play-next-mine"), &url);
        let data = play_next_from(&core, true).unwrap();
        assert_eq!(data["id"], json!(12));
        assert_eq!(data["ids"], json!([404]));
        assert_eq!(data["count"], json!(1));
        assert_eq!(data["can_write"], json!(true));
    }

    #[test]
    fn play_next_creates_the_queue_on_first_use_and_adds_the_game() {
        let me = json!({"id": 7, "username": "james"});
        let queue = play_next_row(51, "james", 7, &[404]);
        let (url, seen) = stub_log(vec![
            (200, json!([])),
            (200, json!([])),
            (200, me),
            (200, json!({"id": 51, "name": "Play Next"})),
            (200, json!({})),
            (200, json!([queue])),
            (200, json!([])),
        ]);
        let core = core_for(&temp_dir("play-next-create"), &url);
        let out = set_play_next_from(&core, 404, true).unwrap();
        assert_eq!(out["created"], json!(true));
        assert_eq!(out["queued"], json!(true));
        assert_eq!(out["play_next"]["id"], json!(51));
        assert_eq!(out["play_next"]["ids"], json!([404]));
        let seen = seen.lock().unwrap();
        assert_eq!(seen.len(), 7);
        assert!(
            seen[3].starts_with("POST /api/collections?is_public=false&is_favorite=false "),
            "{}",
            seen[3]
        );
        assert!(
            seen[3].contains("name=\"name\"\r\n\r\nPlay Next"),
            "{}",
            seen[3]
        );
        assert!(seen[3].contains("Queued from RomMArcade"), "{}", seen[3]);
        assert!(
            seen[4].starts_with("POST /api/collections/51/roms "),
            "{}",
            seen[4]
        );
        assert!(seen[4].ends_with(r#"{"rom_ids":[404]}"#), "{}", seen[4]);
    }

    #[test]
    fn play_next_reuses_an_existing_queue_and_unqueues_without_creating_one() {
        let me = json!({"id": 7, "username": "james"});
        let queue = play_next_row(12, "james", 7, &[404]);
        let (url, seen) = stub_log(vec![
            (200, json!([queue])),
            (200, json!([])),
            (200, me.clone()),
            (200, json!({})),
        ]);
        let core = core_for(&temp_dir("play-next-reuse"), &url);
        let out = set_play_next_from(&core, 409, true).unwrap();
        assert_eq!(out["created"], json!(false));
        assert_eq!(out["play_next"]["ids"], json!([404, 409]));
        assert_eq!(out["play_next"]["count"], json!(2));
        assert_eq!(play_next_from(&core, false).unwrap(), out["play_next"]);
        {
            let seen = seen.lock().unwrap();
            assert_eq!(seen.len(), 4, "nothing is read after the write");
            assert!(
                seen[3].starts_with("POST /api/collections/12/roms "),
                "{}",
                seen[3]
            );
            assert!(seen[3].ends_with(r#"{"rom_ids":[409]}"#), "{}", seen[3]);
        }

        let (url, seen) = stub_log(vec![(200, json!([])), (200, json!([])), (200, me)]);
        let core = core_for(&temp_dir("play-next-unqueue-empty"), &url);
        let out = set_play_next_from(&core, 404, false).unwrap();
        assert_eq!(out["created"], json!(false));
        assert_eq!(out["queued"], json!(false));
        assert_eq!(out["play_next"]["id"], json!(0));
        let seen = seen.lock().unwrap();
        assert_eq!(
            seen.len(),
            3,
            "an unqueue from no queue creates nothing and adds nothing"
        );
    }

    #[test]
    fn play_next_refuses_a_read_only_token_and_adopts_a_queue_created_under_it() {
        let (url, _) = stub_log(vec![
            (403, json!({"detail": "forbidden"})),
            (200, json!({"id": 7, "username": "james"})),
        ]);
        let core = core_for(&temp_dir("play-next-forbidden"), &url);
        let error = set_play_next_from(&core, 404, true).unwrap_err();
        assert_eq!(error.status, 403);
        assert!(error
            .error
            .contains("Play Next needs the collections.write scope"));
        assert!(error.error.contains("pair RomMArcade again"));

        let me = json!({"id": 7, "username": "james"});
        let queue = play_next_row(12, "james", 7, &[]);
        let queued = play_next_row(12, "james", 7, &[404]);
        let (url, seen) = stub_log(vec![
            (200, json!([])),
            (200, json!([])),
            (200, me),
            (409, json!({"detail": "conflict"})),
            (200, json!([queue])),
            (200, json!([])),
            (200, json!({})),
            (200, json!([queued])),
            (200, json!([])),
        ]);
        let core = core_for(&temp_dir("play-next-adopt"), &url);
        let out = set_play_next_from(&core, 404, true).unwrap();
        assert_eq!(out["created"], json!(false));
        assert_eq!(out["queued"], json!(true));
        assert_eq!(out["play_next"]["ids"], json!([404]));
        let seen = seen.lock().unwrap();
        assert!(
            seen[6].starts_with("POST /api/collections/12/roms "),
            "{}",
            seen[6]
        );
    }

    #[test]
    fn emulation_reads_come_from_the_native_core() {
        let core = core_for(&temp_dir("emulation-reads"), "http://127.0.0.1:1");
        let native = &core.native;
        let config = core.status.config();
        let emulators = emulation_emulators_from(native, config, "psx").unwrap();
        assert!(emulators["count"].as_i64().unwrap() >= 1);
        let ids: Vec<&str> = emulators["emulators"]
            .as_array()
            .unwrap()
            .iter()
            .filter_map(|row| row["id"].as_str())
            .collect();
        assert!(ids.contains(&"retroarch"), "got {ids:?}");
        assert!(emulators["emulators"][0]["install_methods"].is_array());

        let bios = emulation_bios_from(native, config, "psx", "").unwrap();
        assert!(bios.get("groups").is_some());
        assert!(bios.get("ready").is_some());
        assert_eq!(bios["platform_known"], json!(true));

        let saves = emulation_saves_from(native, config, "psx", "", false, false).unwrap();
        assert!(saves.get("saves").is_some());
        assert_eq!(saves["platform"], json!("psx"));

        let configs =
            emulation_configs_from(native, config, &json!({"emulator": "retroarch"})).unwrap();
        assert!(configs["total"].as_i64().unwrap() >= 1);
        assert_eq!(
            configs["items"].as_array().unwrap().len(),
            configs["configs"].as_array().unwrap().len()
        );
        assert_eq!(configs["items"][0]["emulator"], json!("retroarch"));
    }

    #[test]
    fn emulation_reads_validate_platforms_filter_configs_and_respect_the_switch() {
        let core = core_for(&temp_dir("emulation-read-errors"), "http://127.0.0.1:1");
        let native = &core.native;
        let config = core.status.config();
        let missing = emulation_bios_from(native, config, "", "").unwrap_err();
        assert_eq!(missing.status, 400);
        assert_eq!(missing.error, "A platform is required.");
        let missing = emulation_saves_from(native, config, "  ", "", false, false).unwrap_err();
        assert_eq!(missing.status, 400);
        assert_eq!(missing.error, "A platform is required.");

        let unknown = emulation_bios_from(native, config, "nope", "").unwrap();
        assert_eq!(unknown["platform_known"], json!(false));
        assert_eq!(unknown["ready"], json!(false));
        assert_eq!(unknown["groups"], json!([]));
        let unknown = emulation_saves_from(native, config, "nope", "", false, false).unwrap();
        assert_eq!(unknown["count"], json!(0));
        assert_eq!(unknown["saves"], json!([]));

        let listed = emulation_configs_from(native, config, &json!({})).unwrap();
        let total = listed["total"].as_i64().unwrap();
        assert!(total >= 10);
        let names: Vec<String> = listed["items"]
            .as_array()
            .unwrap()
            .iter()
            .map(|item| item["name"].as_str().unwrap_or("").to_string())
            .collect();
        let mut sorted = names.clone();
        sorted.sort_by_key(|name| name.to_lowercase());
        assert_eq!(names, sorted, "sorted by name");
        let capped = emulation_configs_from(native, config, &json!({"limit": 3})).unwrap();
        assert_eq!(capped["items"].as_array().unwrap().len(), 3);
        assert_eq!(capped["total"], json!(total));
        assert_eq!(capped["limit"], json!(3));
        let retro =
            emulation_configs_from(native, config, &json!({"emulator": "retroarch"})).unwrap();
        assert!(retro["total"].as_i64().unwrap() < total);
        for item in retro["items"].as_array().unwrap() {
            assert_eq!(item["emulator"], json!("retroarch"));
        }
        let queried = emulation_configs_from(native, config, &json!({"q": "vulkan"})).unwrap();
        let matched = queried["total"].as_i64().unwrap();
        assert!(
            matched >= 1 && matched < total,
            "q narrows the list: {matched}/{total}"
        );

        config
            .update(&json!({"emulation": {"enabled": false}}))
            .unwrap();
        let off = emulation_emulators_from(native, config, "psx").unwrap_err();
        assert_eq!(off.status, 409);
        assert_eq!(
            off.error,
            "Emulator management is turned off. Turn it back on in Settings, Emulators."
        );
    }

    #[test]
    fn debug_payload_masks_secrets_and_names_the_runtime_paths() {
        let dir = temp_dir("debug-payload");
        let store = ConfigStore::new(Some(dir.join("config.json")));
        store
            .add_server(
                "http://romm.local:7676",
                Some(&json!({"mode": "token", "token": "rmm_secret"})),
                "NAS",
                true,
                Some("srv1"),
            )
            .unwrap();
        let status = StatusService::new(store);
        let data = debug_payload(&status);
        assert_eq!(data["product"], json!("RomMArcade"));
        assert_eq!(data["version"], json!(env!("ROMMARCADE_VERSION")));
        assert_eq!(data["user_agent"], json!(crate::domain::romm::USER_AGENT));
        assert!(data["python"].is_null());
        assert!(data["pid"].as_u64().unwrap() > 0);
        let auth = &data["config"]["servers"][0]["auth"];
        assert!(auth["token"].as_str().unwrap().contains('•'));
        assert_eq!(auth["has_secret"], json!(true));
        assert!(!data.to_string().contains("rmm_secret"));
        assert!(data["data_dir"].is_string());
        assert!(data["config_dir"].is_string());
    }

    #[test]
    fn displays_payload_adds_the_configured_display_and_reads_rows() {
        let dir = temp_dir("displays-payload");
        let store = ConfigStore::new(Some(dir.join("config.json")));
        let status = StatusService::new(store);
        let data = displays_payload(&status);
        assert_eq!(data["current"], json!(""));
        assert!(data.get("source").and_then(Value::as_str).is_some());
        assert!(data["displays"].is_array());
        status
            .config()
            .update(&json!({"launch": {"display": "DP-3"}}))
            .unwrap();
        let data = displays_payload(&status);
        assert_eq!(data["current"], json!("DP-3"));
    }

    #[test]
    fn deeplink_push_stores_a_target_the_next_read_takes_once() {
        let core = core_for(&temp_dir("deeplink-queue"), "http://127.0.0.1:1");
        assert!(deeplink_take_payload(&core)["target"].is_null());
        let pushed = deeplink_push_payload(
            &core,
            &json!({"url": "rommarcade://open?rom=180&play=1&name=1942"}),
        )
        .unwrap();
        assert_eq!(pushed["target"]["rom"], json!(180));
        assert_eq!(pushed["target"]["play"], json!(true));
        assert_eq!(pushed["target"]["name"], json!("1942"));
        assert_eq!(pushed["target"]["server"], json!(""));
        let taken = deeplink_take_payload(&core);
        assert_eq!(taken["target"]["rom"], json!(180));
        assert!(deeplink_take_payload(&core)["target"].is_null());
        assert!(deeplink_take_payload(&core)["target"].is_null());

        let by_rom = deeplink_push_payload(
            &core,
            &json!({"rom": 9, "platform": "gba", "name": "Advance", "play": true}),
        )
        .unwrap();
        assert_eq!(by_rom["target"]["rom"], json!(9));
        assert_eq!(by_rom["target"]["platform"], json!("gba"));
        assert_eq!(by_rom["target"]["play"], json!(true));
    }

    #[test]
    fn deeplink_push_rejects_bad_bodies_and_switches_to_a_named_server() {
        let core = core_for(&temp_dir("deeplink-errors"), "http://127.0.0.1:1");
        let empty = deeplink_push_payload(&core, &json!({})).unwrap_err();
        assert_eq!(empty.status, 400);
        assert_eq!(empty.error, "A RomMArcade URL is required.");
        let wrong =
            deeplink_push_payload(&core, &json!({"url": "http://rommarcade/x"})).unwrap_err();
        assert_eq!(wrong.status, 400);
        assert_eq!(wrong.error, "A RomMArcade link starts with rommarcade://");
        let nameless =
            deeplink_push_payload(&core, &json!({"url": "rommarcade://open"})).unwrap_err();
        assert_eq!(nameless.status, 400);
        assert_eq!(
            nameless.error,
            "The link does not name a ROM id or a platform."
        );

        let config = core.status.config();
        config
            .add_server(
                "http://one.local:7676",
                Some(&json!({"mode": "token", "token": "rmm_one"})),
                "One",
                true,
                Some("srv_one"),
            )
            .unwrap();
        config
            .add_server(
                "http://two.local:7676",
                Some(&json!({"mode": "token", "token": "rmm_two"})),
                "Two",
                false,
                Some("srv_two"),
            )
            .unwrap();
        assert_eq!(config.active_server().unwrap()["id"], json!("srv_one"));
        deeplink_push_payload(
            &core,
            &json!({"url": "rommarcade://open?rom=5&server=srv_two"}),
        )
        .unwrap();
        assert_eq!(config.active_server().unwrap()["id"], json!("srv_two"));
    }

    #[test]
    fn similar_payload_resolves_shelf_entries_and_versions() {
        let library = vec![
            json!({"id": 10, "name": "Super Metroid (USA)", "platform_slug": "snes",
                   "platform_display_name": "Super Nintendo", "path_cover_large": "/c.jpg",
                   "is_main_sibling": true, "fs_size_bytes": 100}),
            json!({"id": 11, "name": "Super Metroid (Japan)", "platform_slug": "snes",
                   "url_cover": "http://c/img", "is_main_sibling": false, "fs_size_bytes": 200}),
        ];
        let rows = vec![
            json!({"rom": {"id": 10}, "score": 0.912345,
                   "reasons": [{"facet": "genre", "value": "Action"}]}),
            json!({"rom": {"id": 99, "name": "Super Metroid (Beta)",
                            "sibling_roms": [{"id": 11}, {"id": 10}]}, "score": 0.5}),
            json!({"rom": {"id": 98, "name": "Other Game",
                            "sibling_roms": [{"id": 10}]}}),
            json!({"rom": {"id": 12, "name": "Not On Shelf"}}),
            json!({"rom": {"id": 0}}),
            json!({"not_a_rom": true}),
            json!({"rom": {"id": 11}, "score": "0.25"}),
        ];
        let data = similar_payload(180, &rows, &library);
        let items = data["items"].as_array().unwrap();
        assert_eq!(items.len(), 2);
        assert_eq!(items[0]["id"], json!(10));
        assert_eq!(items[0]["name"], json!("Super Metroid (USA)"));
        assert_eq!(items[0]["platform_name"], json!("Super Nintendo"));
        assert_eq!(items[0]["platform_slug"], json!("snes"));
        assert_eq!(items[0]["cover"], json!(true));
        assert_eq!(items[0]["score"], json!(0.9123));
        assert_eq!(
            items[0]["reasons"],
            json!([{"facet": "genre", "value": "Action"}])
        );
        assert_eq!(items[1]["id"], json!(11));
        assert_eq!(items[1]["platform_name"], json!("snes"));
        assert_eq!(items[1]["cover"], json!(true));
        assert_eq!(items[1]["score"], json!(0.25));
        assert_eq!(items[1]["reasons"], json!([]));
        assert_eq!(data["rom_id"], json!(180));
        assert_eq!(data["unsupported"], json!(false));
    }

    #[test]
    fn similar_roms_reads_the_index_resolves_against_the_library_and_caches() {
        let dir = temp_dir("similar-fetch");
        let rows = json!([
            {"rom": {"id": 12}, "score": 0.87654,
             "reasons": [{"facet": "genre", "value": "Action"}]},
            {"rom": {"id": 404}, "score": 0.1}
        ]);
        let library = json!({"items": [
            {"id": 12, "name": "Super Metroid", "platform_slug": "snes",
             "platform_fs_slug": "snes", "platform_display_name": "SNES",
             "path_cover_large": "/c.jpg",
             "files": [{"file_name": "Super Metroid.sfc", "is_top_level": true,
                        "category": "game"}]}
        ], "total": 1});
        let (url, log) = stub_log(vec![
            (200, rows.clone()),
            (200, library.clone()),
            (200, rows),
            (200, library),
        ]);
        let core = core_for(&dir, &url);
        let first = similar_roms_from(&core, 180, false).unwrap();
        assert_eq!(first["rom_id"], json!(180));
        assert_eq!(first["unsupported"], json!(false));
        let items = first["items"].as_array().unwrap();
        assert_eq!(items.len(), 1);
        assert_eq!(items[0]["id"], json!(12));
        assert_eq!(items[0]["name"], json!("Super Metroid"));
        assert_eq!(items[0]["platform_name"], json!("SNES"));
        assert_eq!(items[0]["cover"], json!(true));
        assert_eq!(items[0]["score"], json!(0.8765));
        assert_eq!(items[0]["reasons"][0]["facet"], json!("genre"));
        assert_eq!(log.lock().unwrap().len(), 2);
        assert!(
            log.lock().unwrap()[0].starts_with("GET /api/roms/180/similar?limit=12 "),
            "{:?}",
            log.lock().unwrap()
        );

        let cached = similar_roms_from(&core, 180, false).unwrap();
        assert_eq!(cached, first);
        assert_eq!(log.lock().unwrap().len(), 2);

        let fresh = similar_roms_from(&core, 180, true).unwrap();
        assert_eq!(fresh["items"].as_array().unwrap().len(), 1);
        // The library snapshot is cached on its own, so only the similarity
        // request went out again.
        assert_eq!(log.lock().unwrap().len(), 3);
    }

    #[test]
    fn similar_roms_on_a_build_without_the_index_reads_unsupported_and_caches_it() {
        let dir = temp_dir("similar-unsupported");
        let (url, log) = stub_log(vec![(405, json!({"detail": "Method Not Allowed"}))]);
        let core = core_for(&dir, &url);
        let data = similar_roms_from(&core, 77, false).unwrap();
        assert_eq!(
            data,
            json!({"rom_id": 77, "items": [], "unsupported": true})
        );
        assert_eq!(log.lock().unwrap().len(), 1);
        let again = similar_roms_from(&core, 77, false).unwrap();
        assert_eq!(again["unsupported"], json!(true));
        assert_eq!(log.lock().unwrap().len(), 1);
    }

    #[test]
    fn rom_media_shapes_documents_screenshots_and_scraped_manuals() {
        let rom = json!({
            "id": 42,
            "has_manual": true,
            "path_manual": "/server/resources/manuals/Game (USA).pdf",
            "manual_metadata": {"title": "Game Manual", "source": "libretro"},
            "url_manual": "http://example/manual.pdf",
            "files": [
                {"id": 30, "category": "manual", "file_name": "BW Manual.txt",
                 "file_size_bytes": 120, "doc_meta": {"author": "James"}},
                {"id": 31, "category": "walkthrough", "file_name": "guide.md",
                 "file_size_bytes": 10, "doc_meta": {"title": "Walk"}},
                {"id": 32, "category": "screenshot", "file_name": "shot.png",
                 "file_size_bytes": 55, "doc_meta": {}},
                {"id": 33, "category": "game", "file_name": "Game.sfc", "file_size_bytes": 9}
            ],
            "merged_screenshots": [
                "/assets/ss/1.png", {"path": "/assets/ss/2.jpg"}, {"path": "/other.png"}, 7
            ],
            "all_user_screenshots": [
                {"id": 5, "file_name": "user.png", "file_size_bytes": 8,
                 "is_public": true, "user_id": 3, "username": "james",
                 "updated_at": "2026-01-02T03:04:05"},
                {"id": 0, "file_name": "skip.png"}
            ]
        });
        let media = rom_media_payload(&rom);
        assert_eq!(media["supported"], json!(true));
        let items = media["manual"]["items"].as_array().unwrap();
        assert_eq!(items.len(), 2);
        assert_eq!(items[0]["id"], json!("scraped"));
        assert_eq!(items[0]["file_id"], Value::Null);
        assert_eq!(items[0]["file_name"], json!("Game (USA).pdf"));
        assert_eq!(items[0]["label"], json!("Game Manual"));
        assert_eq!(items[0]["kind"], json!("pdf"));
        assert_eq!(items[0]["scraped"], json!(true));
        assert_eq!(items[0]["source"], json!("libretro"));
        assert_eq!(items[0]["url"], json!("/api/media/42/manual"));
        assert_eq!(items[1]["id"], json!("file-30"));
        assert_eq!(items[1]["file_id"], json!(30));
        assert_eq!(items[1]["label"], json!("BW Manual.txt"));
        assert_eq!(items[1]["kind"], json!("text"));
        assert_eq!(items[1]["author"], json!("James"));
        assert_eq!(items[1]["url"], json!("/api/media/42/doc/30"));
        assert_eq!(media["manual"]["can_redownload"], json!(true));
        assert_eq!(
            media["manual"]["scrape_url"],
            json!("http://example/manual.pdf")
        );
        assert_eq!(media["walkthroughs"][0]["label"], json!("Walk"));
        assert_eq!(media["walkthroughs"][0]["kind"], json!("md"));
        assert_eq!(media["screenshots"]["files"][0]["id"], json!("file-32"));
        assert_eq!(media["screenshots"]["files"][0]["kind"], json!("image"));
        let scraped = media["screenshots"]["scraped"].as_array().unwrap();
        assert_eq!(scraped.len(), 2);
        assert_eq!(scraped[0]["path"], json!("/assets/ss/1.png"));
        assert_eq!(
            scraped[0]["url"],
            json!("/api/media/42/asset?path=%2Fassets%2Fss%2F1.png")
        );
        let user = media["screenshots"]["user"].as_array().unwrap();
        assert_eq!(user.len(), 1);
        assert_eq!(user[0]["id"], json!(5));
        assert_eq!(user[0]["is_public"], json!(true));
        assert_eq!(user[0]["username"], json!("james"));
        assert_eq!(
            user[0]["url"],
            json!("/api/screenshot/5?v=2026-01-02T03%3A04%3A05")
        );
    }

    #[test]
    fn rom_media_falls_back_to_gallery_user_screenshots_and_reports_unsupported() {
        let rom = json!({
            "id": 7,
            "files": [{"id": 1, "category": "game", "file_name": "x.nes"}],
            "user_screenshots": [
                {"id": 9, "file_name": "gallery.png", "is_gallery": true},
                {"id": 10, "file_name": "hidden.png", "is_gallery": false},
                {"id": 11, "file_name": "default.png"}
            ]
        });
        let media = rom_media_payload(&rom);
        let user = media["screenshots"]["user"].as_array().unwrap();
        assert_eq!(user.len(), 2);
        assert_eq!(user[0]["id"], json!(9));
        assert_eq!(user[1]["id"], json!(11));
        assert_eq!(media["supported"], json!(true));
        assert_eq!(media["manual"]["items"], json!([]));
        assert_eq!(media["manual"]["can_redownload"], json!(false));
        let bare = rom_media_payload(&json!({"id": 8, "files": []}));
        assert_eq!(bare["supported"], json!(false));
        let with_key = rom_media_payload(&json!({"id": 8, "has_manual": false}));
        assert_eq!(with_key["supported"], json!(true));
    }

    #[test]
    fn rom_media_reads_the_detail_and_refuses_tools_and_hidden_platforms() {
        let dir = temp_dir("rom-media");
        let game = json!({
            "id": 180, "name": "Mega Game", "platform_slug": "snes", "platform_fs_slug": "snes",
            "has_manual": true, "path_manual": "/m/manual.pdf",
            "files": [{"id": 31, "category": "game", "file_name": "Game.sfc", "is_top_level": true}]
        });
        let (url, log) = stub_log(vec![
            (200, game.clone()),
            (200, game.clone()),
            (200, json!({})),
            (200, json!({"items": []})),
        ]);
        let core = core_for(&dir, &url);
        let data = rom_media_from(&core, 180, false).unwrap();
        assert_eq!(data["media"]["supported"], json!(true));
        assert_eq!(
            data["media"]["manual"]["items"].as_array().unwrap().len(),
            1
        );
        assert!(log.lock().unwrap()[0].starts_with("GET /api/roms/180 "));

        core.status
            .config()
            .update(&json!({"platforms": {"hidden": ["snes"]}}))
            .unwrap();
        let hidden = rom_media_from(&core, 180, false).unwrap_err();
        assert_eq!(hidden.status, 404);
        assert_eq!(hidden.error, "That game is not on this device.");
        core.status
            .config()
            .update(&json!({"platforms": {"hidden": []}}))
            .unwrap();

        let tool = rom_media_from(&core, 180, false).unwrap_err();
        assert_eq!(tool.status, 404);
        assert_eq!(tool.error, "That RomM entry is not a game.");
        assert_eq!(log.lock().unwrap().len(), 4);
        assert!(
            log.lock().unwrap()[3].starts_with("GET /api/roms?"),
            "{:?}",
            log.lock().unwrap()
        );
    }

    #[test]
    fn rescan_queues_a_quick_scan_of_one_game_and_maps_refusals() {
        let dir = temp_dir("rom-rescan");
        let (url, log) = stub_log(vec![
            (200, json!({"task_id": "abc"})),
            (403, json!({"detail": "forbidden"})),
            (409, json!({"detail": "busy"})),
            (500, json!({"detail": "boom"})),
        ]);
        let core = core_for(&dir, &url);
        let ok = rescan_rom_from(&core, 9).unwrap();
        assert_eq!(ok, json!({"ok": true, "queued": true, "rom_id": 9}));
        assert!(log.lock().unwrap()[0].starts_with("POST /api/tasks/scan "));
        assert!(log.lock().unwrap()[0].contains("\"roms_ids\":[9]"));
        assert!(log.lock().unwrap()[0].contains("\"type\":\"quick\""));

        let refused = rescan_rom_from(&core, 9).unwrap_err();
        assert_eq!(refused.status, 400);
        assert_eq!(
            refused.error,
            "RomM refused the scan: this client token needs the tasks.run scope."
        );
        let busy = rescan_rom_from(&core, 9).unwrap_err();
        assert_eq!(busy.status, 409);
        assert_eq!(busy.error, "busy");
        let failed = rescan_rom_from(&core, 9).unwrap_err();
        assert_eq!(failed.status, 502);
    }

    #[test]
    fn delete_rom_file_removes_the_last_game_and_clears_the_library_cache() {
        let dir = temp_dir("rom-delete-last");
        let rom = json!({
            "id": 10, "name": "Solo", "platform_slug": "snes", "platform_fs_slug": "snes",
            "files": [
                {"id": 30, "category": "manual", "file_name": "manual.pdf", "is_top_level": false},
                {"id": 31, "category": "game", "file_name": "Solo.sfc", "is_top_level": true}
            ]
        });
        let (url, log) = stub_log(vec![
            (200, rom.clone()),
            (200, json!({"successful_items": 1, "errors": []})),
            (200, rom),
            (
                200,
                json!({"successful_items": 0, "errors": ["disk is read-only"]}),
            ),
        ]);
        let core = core_for(&dir, &url);
        core.shelf.put("srv1", vec![json!({"id": 10})]);
        let data = delete_rom_file_from(&core, 10, 31).unwrap();
        assert_eq!(data["ok"], json!(true));
        assert_eq!(data["game_removed"], json!(true));
        assert_eq!(data["files_left"], json!(0));
        assert_eq!(
            data["removed"],
            json!({"file_id": 31, "file_name": "Solo.sfc", "category": "game"})
        );
        assert!(core.shelf.is_empty());
        assert!(log.lock().unwrap()[1].starts_with("POST /api/roms/delete "));
        assert!(log.lock().unwrap()[1].contains("\"roms\":[10]"));

        let refused = delete_rom_file_from(&core, 10, 31).unwrap_err();
        assert_eq!(refused.status, 409);
        assert_eq!(refused.error, "disk is read-only");
    }

    #[test]
    fn delete_rom_file_handles_shared_games_tools_and_missing_rows() {
        let dir = temp_dir("rom-delete-shared");
        let rom = json!({
            "id": 20, "platform_slug": "snes", "platform_fs_slug": "snes",
            "files": [
                {"id": 40, "category": "game", "file_name": "A.sfc", "is_top_level": true},
                {"id": 41, "category": "hack", "file_name": "B.sfc", "is_top_level": true},
                {"id": 43, "category": "manual", "file_name": "m.pdf", "is_top_level": false}
            ]
        });
        let (url, log) = stub_log(vec![
            (200, rom.clone()),
            (200, json!({"ok": true})),
            (200, rom.clone()),
            (200, rom.clone()),
            (200, rom),
            (403, json!({"detail": "forbidden"})),
        ]);
        let core = core_for(&dir, &url);
        let data = delete_rom_file_from(&core, 20, 40).unwrap();
        assert_eq!(data["game_removed"], json!(false));
        assert_eq!(data["files_left"], json!(2));
        assert_eq!(data["removed"]["category"], json!("game"));
        assert!(log.lock().unwrap()[1].starts_with("DELETE /api/roms/20/files/40 "));

        let tool = delete_rom_file_from(&core, 20, 43).unwrap_err();
        assert_eq!(tool.status, 400);
        assert!(tool.error.contains("That file is not a ROM."));
        let missing = delete_rom_file_from(&core, 20, 99).unwrap_err();
        assert_eq!(missing.status, 404);
        assert_eq!(missing.error, "That file is no longer part of this game.");
        let refused = delete_rom_file_from(&core, 20, 41).unwrap_err();
        assert_eq!(refused.status, 400);
        assert_eq!(
            refused.error,
            "RomM refused the removal: this client token needs the roms.write scope, and its RomM account needs permission to delete ROMs. Pair RomMArcade again, or add the scope to its token in RomM."
        );
        assert_eq!(log.lock().unwrap().len(), 6);
    }

    fn base64_encode(data: &[u8]) -> String {
        const TABLE: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
        let mut out = String::new();
        for chunk in data.chunks(3) {
            let first = chunk[0] as u32;
            let second = if chunk.len() > 1 { chunk[1] as u32 } else { 0 };
            let third = if chunk.len() > 2 { chunk[2] as u32 } else { 0 };
            let triple = (first << 16) | (second << 8) | third;
            out.push(TABLE[((triple >> 18) & 0x3F) as usize] as char);
            out.push(TABLE[((triple >> 12) & 0x3F) as usize] as char);
            out.push(if chunk.len() > 1 {
                TABLE[((triple >> 6) & 0x3F) as usize] as char
            } else {
                '='
            });
            out.push(if chunk.len() > 2 {
                TABLE[(triple & 0x3F) as usize] as char
            } else {
                '='
            });
        }
        out
    }

    #[test]
    fn soundtrack_inspect_reads_tags_and_validates_the_audio_upload() {
        let bare = [0xFFu8, 0xFB, 0x90, 0x00, 1, 2, 3, 4];
        let tagged = crate::domain::audiotags::write_tags(
            "03 - Green Hill.mp3",
            &bare,
            &json!({"title": "Green Hill", "artist": "Sega", "album": "Sonic OST",
                    "year": "1991", "track": "3/12"}),
        );
        let content = base64_encode(&tagged);
        let data = inspect_soundtrack_payload(&json!({
            "file_name": "03 - Green Hill.mp3",
            "content": content,
        }))
        .unwrap();
        assert_eq!(data["file_name"], json!("03 - Green Hill.mp3"));
        assert_eq!(data["format"], json!("mp3"));
        assert_eq!(data["size"], json!(tagged.len()));
        assert_eq!(data["tags"]["title"], json!("Green Hill"));
        assert_eq!(data["tags"]["artist"], json!("Sega"));
        assert_eq!(data["tags"]["year"], json!("1991"));
        assert_eq!(data["tags"]["track"], json!("3/12"));
        assert_eq!(data["rewritable"], json!(true));

        let ogg = base64_encode(b"OggS\x00\x00");
        let data =
            inspect_soundtrack_payload(&json!({"file_name": "song.ogg", "content": ogg})).unwrap();
        assert_eq!(data["format"], json!(""));
        assert_eq!(data["tags"], json!({}));
        assert_eq!(data["rewritable"], json!(false));

        let missing =
            inspect_soundtrack_payload(&json!({"file_name": "", "content": "AAAA"})).unwrap_err();
        assert_eq!(missing.status, 400);
        assert_eq!(missing.error, "Choose an audio file to upload.");
        let bad_name =
            inspect_soundtrack_payload(&json!({"file_name": "../x.mp3", "content": "AAAA"}))
                .unwrap_err();
        assert_eq!(
            bad_name.error,
            "That file name cannot be stored on the server."
        );
        let not_audio =
            inspect_soundtrack_payload(&json!({"file_name": "notes.txt", "content": "AAAA"}))
                .unwrap_err();
        assert_eq!(
            not_audio.error,
            "RomM plays mp3, ogg, opus, m4a, aac, wav, flac, spc, vgm and gym."
        );
        let bad_b64 = inspect_soundtrack_payload(&json!({"file_name": "a.mp3", "content": "YQ"}))
            .unwrap_err();
        assert_eq!(bad_b64.error, "That file did not arrive intact. Try again.");
        let spaced = inspect_soundtrack_payload(&json!({"file_name": "a.mp3", "content": "YQ== "}))
            .unwrap_err();
        assert_eq!(spaced.error, "That file did not arrive intact. Try again.");
    }

    fn media_rom_fixture() -> Value {
        json!({
            "id": 180, "name": "Mega Game", "platform_slug": "snes", "platform_fs_slug": "snes",
            "has_manual": true, "path_manual": "/m/manual.pdf",
            "files": [
                {"id": 31, "category": "game", "file_name": "Game.sfc", "is_top_level": true},
                {"id": 32, "category": "manual", "file_name": "guide.pdf", "is_top_level": false}
            ]
        })
    }

    #[test]
    fn media_doc_upload_posts_the_multipart_file_and_repaints_the_media() {
        let dir = temp_dir("media-upload");
        let content = base64_encode(b"%PDF-1.4 hello");
        let (url, log) = stub_log(vec![
            (200, json!({"id": 9, "file_name": "guide.pdf"})),
            (200, media_rom_fixture()),
        ]);
        let core = core_for(&dir, &url);
        let data = upload_rom_doc_from(
            &core,
            180,
            "manual",
            &json!({"file_name": "guide.pdf", "content": content}),
        )
        .unwrap();
        assert_eq!(data["ok"], json!(true));
        assert_eq!(data["result"]["id"], json!(9));
        assert_eq!(
            data["media"]["manual"]["items"][1]["file_name"],
            json!("guide.pdf")
        );
        let first = log.lock().unwrap()[0].clone();
        assert!(
            first.starts_with("POST /api/roms/180/manuals/files "),
            "{first}"
        );
        assert!(
            first
                .contains("name=\"guide.pdf\"; filename=\"guide.pdf\"; filename*=UTF-8''guide.pdf"),
            "{first}"
        );
        assert!(first.contains("%PDF-1.4 hello"), "{first}");

        let err = upload_rom_doc_from(&core, 180, "walkthrough", &json!({})).unwrap_err();
        assert_eq!(err.error, "Choose a walkthrough file to upload.");
        let err = upload_rom_doc_from(
            &core,
            180,
            "manual",
            &json!({"file_name": "a/b.pdf", "content": "AAAA"}),
        )
        .unwrap_err();
        assert_eq!(err.error, "That file name cannot be stored on the server.");
        let err = upload_rom_doc_from(&core, 180, "screenshot", &json!({})).unwrap_err();
        assert_eq!(err.error, "Unknown media category.");
        let err =
            upload_rom_screenshot_from(&core, 180, &json!({"file_name": "s.png", "content": "YQ"}))
                .unwrap_err();
        assert_eq!(err.error, "The screenshot file could not be decoded.");
    }

    #[test]
    fn screenshot_upload_uses_the_screenshot_file_part_and_other_media_writes_hit_their_paths() {
        let dir = temp_dir("media-writes");
        let content = base64_encode(b"\x89PNG\r\n");
        let rom = media_rom_fixture();
        let (url, log) = stub_log(vec![
            (200, json!({"id": 5})),
            (200, rom.clone()),
            (200, json!({"ok": true})),
            (200, rom.clone()),
            (200, json!({"ok": true})),
            (200, rom.clone()),
            (200, json!({})),
            (200, rom.clone()),
            (200, json!({"ok": true})),
            (200, rom.clone()),
            (200, json!({"queued": true})),
            (200, rom),
        ]);
        let core = core_for(&dir, &url);
        let data = upload_rom_screenshot_from(
            &core,
            180,
            &json!({"file_name": "shot.png", "content": content}),
        )
        .unwrap();
        assert_eq!(data["ok"], json!(true));
        assert_eq!(data["result"]["id"], json!(5));
        {
            let log = log.lock().unwrap();
            let entry = &log[0];
            assert!(
                entry.starts_with("POST /api/screenshots?rom_id=180 "),
                "{entry}"
            );
            assert!(
                entry.contains("name=\"screenshotFile\"; filename=\"shot.png\""),
                "{entry}"
            );
        }
        delete_rom_screenshot_from(&core, 180, 44).unwrap();
        assert!(log.lock().unwrap()[2].starts_with("DELETE /api/screenshots/44 "));
        delete_rom_doc_from(
            &core,
            180,
            &json!({"category": "walkthrough", "file_id": 32}),
        )
        .unwrap();
        assert!(log.lock().unwrap()[4].starts_with("DELETE /api/roms/180/walkthroughs/files/32 "));
        redownload_manual_from(&core, 180).unwrap();
        assert!(log.lock().unwrap()[6].starts_with("POST /api/roms/180/manuals/redownload "));
        delete_scraped_manual_from(&core, 180).unwrap();
        assert!(log.lock().unwrap()[8].starts_with("DELETE /api/roms/180/manuals "));
        let data = add_gamefaqs_walkthrough_from(
            &core,
            180,
            &json!({"url": "https://gamefaqs.gamespot.com/snes/588488/faqs/1"}),
        )
        .unwrap();
        assert_eq!(data["ok"], json!(true));
        {
            let log = log.lock().unwrap();
            let entry = &log[10];
            assert!(
                entry.starts_with("POST /api/roms/180/walkthroughs/gamefaqs "),
                "{entry}"
            );
            assert!(
                entry.contains("\"url\":\"https://gamefaqs.gamespot.com/snes/588488/faqs/1\""),
                "{entry}"
            );
        }
        let bad = add_gamefaqs_walkthrough_from(&core, 180, &json!({"url": "http://example/x"}))
            .unwrap_err();
        assert_eq!(
            bad.error,
            "Paste an https://gamefaqs.gamespot.com guide URL."
        );
        let no_category = delete_rom_doc_from(&core, 180, &json!({})).unwrap_err();
        assert_eq!(
            no_category.error,
            "Say whether the file is a manual or a walkthrough."
        );
        let no_id = delete_rom_doc_from(&core, 180, &json!({"category": "manual"})).unwrap_err();
        assert_eq!(no_id.error, "A file id is required.");
    }

    #[test]
    fn media_writes_turn_a_scope_refusal_into_the_python_sentence() {
        let dir = temp_dir("media-403");
        let content = base64_encode(b"data");
        let (url, _log) = stub_log(vec![
            (403, json!({"detail": "forbidden"})),
            (403, json!({"detail": "forbidden"})),
        ]);
        let core = core_for(&dir, &url);
        let refused = upload_rom_doc_from(
            &core,
            180,
            "manual",
            &json!({"file_name": "m.pdf", "content": content.clone()}),
        )
        .unwrap_err();
        assert_eq!(refused.status, 400);
        assert_eq!(
            refused.error,
            "RomM refused the manual upload: this client token needs the roms.write scope. Re-pair the server or create a token with roms.write in RomM."
        );
        let screenshot = upload_rom_screenshot_from(
            &core,
            180,
            &json!({"file_name": "s.png", "content": content}),
        )
        .unwrap_err();
        assert_eq!(screenshot.status, 400);
        assert_eq!(
            screenshot.error,
            "RomM refused the screenshot upload: this client token needs the assets.write scope. Re-pair the server or create a token with assets.write in RomM."
        );
    }

    #[test]
    fn firmware_rows_add_target_installed_and_platform() {
        let dir = temp_dir("firmware-rows");
        let bios_root = dir.join("bios");
        std::fs::create_dir_all(bios_root.join("psx")).unwrap();
        std::fs::write(bios_root.join("psx").join("scph1001.bin"), b"bios").unwrap();
        let platform = json!({"id": 180, "fs_slug": "psx", "slug": "psx"});
        let items = vec![
            json!({"id": 7, "file_name": "scph1001.bin", "file_path": "bios/psx"}),
            json!({"id": 8, "file_name": "missing.bin", "file_path": "bios/psx"}),
        ];
        let rows = firmware_rows(&platform, items, bios_root.to_str().unwrap());
        assert_eq!(
            rows[0]["target"],
            json!(bios_root
                .join("psx")
                .join("scph1001.bin")
                .to_string_lossy()
                .to_string())
        );
        assert_eq!(rows[0]["installed"], json!(true));
        assert_eq!(rows[0]["platform"], json!("psx"));
        assert_eq!(rows[1]["installed"], json!(false));
        let no_root = firmware_rows(
            &json!({"id": 1, "slug": "snes"}),
            vec![json!({"id": 2, "file_name": "a.bin"})],
            "",
        );
        assert_eq!(no_root[0]["target"], json!(""));
        assert_eq!(no_root[0]["installed"], json!(false));
        assert_eq!(no_root[0]["platform"], json!("snes"));
    }

    #[test]
    fn firmware_reads_platforms_then_romm_firmware() {
        let dir = temp_dir("firmware-get");
        let (url, log) = stub_log(vec![
            (
                200,
                json!([{"id": 180, "slug": "psx", "fs_slug": "psx", "name": "PlayStation"}]),
            ),
            (
                200,
                json!([{"id": 7, "file_name": "scph1001.bin", "file_path": "bios/psx"}]),
            ),
        ]);
        let core = core_for(&dir, &url);
        let data = firmware_from(&core, 180).unwrap();
        let rows = data["firmware"].as_array().unwrap();
        assert_eq!(rows.len(), 1);
        assert_eq!(rows[0]["platform"], json!("psx"));
        assert!(rows[0]["target"].is_string());
        assert!(rows[0]["installed"].is_boolean());
        let log = log.lock().unwrap();
        assert_eq!(log.len(), 2);
        assert!(log[0].starts_with("GET /api/platforms "), "{}", log[0]);
        assert!(
            log[1].starts_with("GET /api/firmware?platform_id=180 "),
            "{}",
            log[1]
        );
    }

    #[test]
    fn firmware_swallows_romm_firmware_errors_and_missing_platforms() {
        let dir = temp_dir("firmware-empty");
        let (url, _log) = stub_log(vec![(200, json!([])), (502, json!({"detail": "down"}))]);
        let core = core_for(&dir, &url);
        let data = firmware_from(&core, 999).unwrap();
        assert_eq!(data["firmware"], json!([]));
    }

    #[test]
    fn firmware_delete_posts_the_delete_body_and_maps_scope_refusal() {
        let dir = temp_dir("firmware-delete");
        let (url, log) = stub_log(vec![
            (200, json!({"deleted": 7})),
            (403, json!({"detail": "forbidden"})),
        ]);
        let core = core_for(&dir, &url);
        let data = delete_firmware_from(&core, 7).unwrap();
        assert_eq!(data, json!({"deleted": 7}));
        {
            let log = log.lock().unwrap();
            assert!(
                log[0].starts_with("POST /api/firmware/delete "),
                "{}",
                log[0]
            );
            assert!(log[0].contains("\"firmware\":[7]"), "{}", log[0]);
            assert!(log[0].contains("\"delete_from_fs\":[7]"), "{}", log[0]);
        }
        let refused = delete_firmware_from(&core, 8).unwrap_err();
        assert_eq!(refused.status, 400);
        assert_eq!(
            refused.error,
            "RomM refused the delete: this client token needs the firmware.write scope. Re-pair the server or create a token with firmware.write in RomM."
        );
    }

    #[test]
    fn firmware_upload_streams_the_spooled_file_then_refreshes_the_list() {
        let dir = temp_dir("firmware-upload");
        let content = base64_encode(b"\x00PS3UPDAT.PUP bytes");
        let (url, log) = stub_log(vec![
            (200, json!({"id": 7, "file_name": "PS3UPDAT.PUP"})),
            (
                200,
                json!([{"id": 180, "slug": "ps3", "fs_slug": "ps3", "name": "PS3"}]),
            ),
            (
                200,
                json!([{"id": 7, "file_name": "PS3UPDAT.PUP", "file_path": "bios/ps3"}]),
            ),
        ]);
        let core = core_for(&dir, &url);
        let data = upload_firmware_from(
            &core,
            &json!({"platform_id": 180, "file_name": " PS3UPDAT.PUP ", "content": content}),
        )
        .unwrap();
        assert_eq!(data["uploaded"]["id"], json!(7));
        assert_eq!(data["firmware"][0]["platform"], json!("ps3"));
        {
            let log = log.lock().unwrap();
            assert_eq!(log.len(), 3);
            assert!(
                log[0].starts_with("POST /api/firmware?platform_id=180 "),
                "{}",
                log[0]
            );
            assert!(
                log[0].contains("name=\"files\"; filename=\"PS3UPDAT.PUP\""),
                "{}",
                log[0]
            );
            assert!(
                log[0].contains("Content-Type: application/octet-stream"),
                "{}",
                log[0]
            );
            assert!(log[1].starts_with("GET /api/platforms "));
            assert!(log[2].starts_with("GET /api/firmware?platform_id=180 "));
        }

        let missing = upload_firmware_from(&core, &json!({})).unwrap_err();
        assert_eq!(
            missing.error,
            "Choose a BIOS file and a platform to upload it to."
        );
        let bad = upload_firmware_from(
            &core,
            &json!({"platform_id": 180, "file_name": "b.bin", "content": "AAAA!"}),
        )
        .unwrap_err();
        assert_eq!(bad.error, "The BIOS file could not be decoded.");
    }

    #[test]
    fn music_home_gathers_totals_games_and_playlists() {
        let dir = temp_dir("music-home");
        let (url, log) = stub_log(vec![
            (
                200,
                json!({"total_tracks": 12, "total_duration_seconds": 345.5}),
            ),
            (
                200,
                json!({
                    "items": [{
                        "rom_id": 5, "name": "Metroid OST", "platform_name": "SNES",
                        "platform_slug": "snes", "platform_id": 3, "count": 4,
                        "cover_url": "c.png",
                    }],
                    "total": 1,
                }),
            ),
            (
                200,
                json!([{
                    "id": 9, "name": "Favorites", "description": "", "is_public": true,
                    "owner_username": "james", "track_count": 3,
                    "created_at": "a", "updated_at": "b",
                }]),
            ),
        ]);
        let core = core_for(&dir, &url);
        let home = music_home_from(&core, false).unwrap();
        assert_eq!(home["tracks"], json!(12));
        assert_eq!(home["duration"], json!(345.5));
        assert_eq!(home["games_total"], json!(1));
        assert_eq!(home["games"][0]["cover"], json!("/api/cover/5?size=small"));
        assert_eq!(home["games"][0]["has_cover"], json!(true));
        assert_eq!(home["playlists"][0]["tracks"], json!(3));
        assert_eq!(home["playlists"][0]["public"], json!(true));
        assert_eq!(home["error"], json!(""));
        let log = log.lock().unwrap();
        assert_eq!(log.len(), 3);
        assert!(log[0].starts_with("GET /api/music/stats "), "{}", log[0]);
        assert!(log[1].starts_with("GET /api/music/games?"), "{}", log[1]);
        assert!(log[1].contains("limit=60"), "{}", log[1]);
        assert!(log[1].contains("order_by=value"), "{}", log[1]);
        assert!(
            log[2].starts_with("GET /api/music/playlists "),
            "{}",
            log[2]
        );
    }

    #[test]
    fn music_home_reports_the_first_error_only_when_stats_are_missing() {
        let dir = temp_dir("music-home-error");
        let (url, _log) = stub_log(vec![
            (502, json!({"detail": "down"})),
            (200, json!({"items": [], "total": 0})),
            (200, json!([])),
        ]);
        let core = core_for(&dir, &url);
        let home = music_home_from(&core, true).unwrap();
        assert!(!home["error"].as_str().unwrap().is_empty());
        assert_eq!(home["games"], json!([]));
        assert_eq!(home["playlists"], json!([]));

        let dir2 = temp_dir("music-home-partial");
        let (url2, _log2) = stub_log(vec![
            (200, json!({"total_tracks": 1})),
            (500, json!({"detail": "boom"})),
            (200, json!([])),
        ]);
        let core2 = core_for(&dir2, &url2);
        let partial = music_home_from(&core2, false).unwrap();
        assert_eq!(partial["error"], json!(""));
        assert_eq!(partial["tracks"], json!(1));
        assert_eq!(partial["games"], json!([]));
    }

    #[test]
    fn music_games_and_facets_pass_filters_shape_pages_and_validate_kind() {
        let dir = temp_dir("music-games");
        let (url, log) = stub_log(vec![
            (200, json!({"items": [], "total": 0})),
            (401, json!({"detail": "unauthorized"})),
        ]);
        let core = core_for(&dir, &url);
        let page = music_games_from(
            &core,
            &json!({"limit": "5", "search": "zelda", "bogus": "x"}),
        )
        .unwrap();
        assert_eq!(page["items"], json!([]));
        assert_eq!(page["total"], json!(0));
        {
            let log = log.lock().unwrap();
            assert!(log[0].starts_with("GET /api/music/games?"), "{}", log[0]);
            assert!(log[0].contains("limit=5"), "{}", log[0]);
            assert!(log[0].contains("search=zelda"), "{}", log[0]);
            assert!(!log[0].contains("bogus"), "{}", log[0]);
        }
        let failure = music_games_from(&core, &json!({})).unwrap_err();
        assert_eq!(failure.status, 502);
        let err = music_facets_from(&core, "nonsense", &json!({})).unwrap_err();
        assert_eq!(err.status, 404);
        assert_eq!(err.error, "No such jukebox list.");

        let dir2 = temp_dir("music-facets");
        let (url2, log2) = stub_log(vec![
            (
                200,
                json!({"items": [{"id": 3, "slug": "snes", "name": "SNES", "count": 2}]}),
            ),
            (
                200,
                json!({"items": [{"value": "OST", "count": 2}, {"value": "", "count": 1}], "total": 2}),
            ),
        ]);
        let core2 = core_for(&dir2, &url2);
        let platforms = music_facets_from(
            &core2,
            "Platforms",
            &json!({"limit": 200, "order_by": "value"}),
        )
        .unwrap();
        assert_eq!(
            platforms["items"],
            json!([{"id": 3, "slug": "snes", "name": "SNES", "count": 2}])
        );
        assert_eq!(platforms["total"], json!(1));
        assert_eq!(platforms["limit"], json!(1));
        assert_eq!(platforms["offset"], json!(0));
        let albums = music_facets_from(&core2, "albums", &json!({})).unwrap();
        assert_eq!(albums["items"], json!([{"value": "OST", "count": 2}]));
        assert_eq!(albums["total"], json!(2));
        let log2 = log2.lock().unwrap();
        assert!(
            log2[0].starts_with("GET /api/music/platforms?"),
            "{}",
            log2[0]
        );
        assert!(log2[1].starts_with("GET /api/music/albums "), "{}", log2[1]);
    }

    #[test]
    fn music_favorite_stars_unstars_and_maps_scope_refusal() {
        let dir = temp_dir("music-favorite");
        let (url, log) = stub_log(vec![
            (200, json!({"ok": true})),
            (200, Value::Null),
            (403, json!({"detail": "forbidden"})),
        ]);
        let core = core_for(&dir, &url);
        let starred = set_music_favorite_from(
            &core,
            &json!({"rom_file_ids": [5, "7", 0, "x", -1, 5], "favorite": true}),
        )
        .unwrap();
        assert_eq!(
            starred,
            json!({"ok": true, "rom_file_ids": [5, 7, 5], "favorite": true})
        );
        let unstarred =
            set_music_favorite_from(&core, &json!({"rom_file_ids": [5], "favorite": false}))
                .unwrap();
        assert_eq!(
            unstarred,
            json!({"ok": true, "rom_file_ids": [5], "favorite": false})
        );
        {
            let log = log.lock().unwrap();
            assert!(
                log[0].starts_with("POST /api/music/favorites "),
                "{}",
                log[0]
            );
            assert!(log[0].contains("\"rom_file_ids\":[5,7,5]"), "{}", log[0]);
            assert!(
                log[1].starts_with("DELETE /api/music/favorites "),
                "{}",
                log[1]
            );
            assert!(log[1].contains("\"rom_file_ids\":[5]"), "{}", log[1]);
        }
        let refused = set_music_favorite_from(&core, &json!({"rom_file_ids": [5]})).unwrap_err();
        assert_eq!(refused.status, 400);
        assert_eq!(
            refused.error,
            "RomM refused the star: this client token needs the roms.user.write scope."
        );
        let empty = set_music_favorite_from(&core, &json!({"rom_file_ids": [0, "x"]})).unwrap_err();
        assert_eq!(empty.error, "Send the track ids to star.");
    }

    #[test]
    fn chosen_input_emulator_prefers_the_choice_then_first_installed_then_default() {
        let mapping = json!({
            "platform": "3ds",
            "launcher": "azahar",
            "launcher_name": "Azahar",
            "emulators": [
                {"id": "citra", "name": "Citra", "installed": false},
                {"id": "azahar", "name": "Azahar", "installed": true},
                {"id": "lime3ds", "name": "Lime3DS", "installed": false},
            ],
        });
        assert_eq!(
            chosen_input_emulator(&mapping, "lime3ds"),
            ("lime3ds".to_string(), "Lime3DS".to_string())
        );
        assert_eq!(
            chosen_input_emulator(&mapping, ""),
            ("azahar".to_string(), "Azahar".to_string())
        );
        let both_installed = json!({
            "platform": "3ds",
            "launcher": "azahar",
            "launcher_name": "Azahar",
            "emulators": [
                {"id": "citra", "name": "Citra", "installed": true},
                {"id": "azahar", "name": "Azahar", "installed": true},
            ],
        });
        assert_eq!(
            chosen_input_emulator(&both_installed, ""),
            ("citra".to_string(), "Citra".to_string())
        );
        let none_installed = json!({
            "platform": "3ds",
            "launcher": "azahar",
            "launcher_name": "Azahar",
            "emulators": [
                {"id": "citra", "name": "Citra", "installed": false},
                {"id": "azahar", "name": "Azahar", "installed": false},
            ],
        });
        assert_eq!(
            chosen_input_emulator(&none_installed, ""),
            ("azahar".to_string(), "Azahar".to_string())
        );
        assert_eq!(input_py_text(Some(&json!(null))), "");
        assert_eq!(input_py_text(Some(&json!("3ds"))), "3ds");
        assert_eq!(input_py_text(Some(&json!(7))), "7");
    }
}
