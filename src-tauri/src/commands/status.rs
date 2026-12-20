use std::collections::HashMap;
use std::sync::{Arc, Mutex, PoisonError};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

use crate::backend::BackendView;
use crate::commands::core::{
    active_client, active_server_id, controllers_payload, emulation_status_from, or_empty,
    CommandError, CoreState,
};
use crate::commands::emulation::away;
use crate::deeplink::DeeplinkStatus;
use crate::domain::config::ConfigStore;
use crate::domain::{audio, hardware};

/// The files the bundle carries as Tauri resources, relative to the resource
/// directory.  The Python app names the same three libraries in
/// `rommarcade/native/`.
pub const NATIVE_LIBRARIES: [&str; 3] = [
    "native/libemulibrary.so",
    "native/emulibrary.dll",
    "native/libemulibrary.dylib",
];

#[derive(Clone, Debug, Deserialize, PartialEq, Eq, Serialize)]
pub struct AppStatus {
    /// Same number as `pyproject.toml` / `rommarcade.__version__`.
    pub version: String,
    /// Same stamp `packaging/stamp_build.py` writes; empty in a source checkout.
    pub build: String,
    pub runtime: String,
    /// Trusted maximised state of the main window.  `None` (JSON `null`) means
    /// no trustworthy value exists yet, so the window control stays neutral
    /// instead of painting a Maximize glyph the window manager will contradict.
    pub maximized: Option<bool>,
    /// `"bundled"` when this build carries the sidecar payload, `"absent"`
    /// otherwise.  `backend` alone decides State A vs B; `absent` is State A.
    pub backend: String,
    /// Short, cause-shaped failure reason while the supervisor is failed
    /// (`None` while starting, ready or absent).  Non-null is the only State B
    /// trigger; the frontend never renders it in the body, only in Details.
    pub backend_error: Option<String>,
    /// Sidecar log file named by its ready file, when one was written.
    pub log_path: Option<String>,
    /// Whether this shell is the registered `rommarcade://` handler, and why
    /// not when it is not (#467).  The About dialog renders it; a failure is
    /// never silent.
    pub deeplink: DeeplinkStatus,
}

/// The status value, split out from the command so tests can call it without a
/// Tauri runtime.
pub fn status_payload(
    maximized: Option<bool>,
    backend: BackendView,
    deeplink: DeeplinkStatus,
) -> AppStatus {
    AppStatus {
        version: env!("ROMMARCADE_VERSION").to_string(),
        build: env!("ROMMARCADE_BUILD").to_string(),
        runtime: "tauri".to_string(),
        maximized,
        backend: backend.backend,
        backend_error: backend.backend_error,
        log_path: backend.log_path,
        deeplink,
    }
}

#[tauri::command]
pub fn app_status(
    window: tauri::WebviewWindow,
    maximized: tauri::State<'_, crate::window_state::WindowState>,
    backend: tauri::State<'_, crate::backend::Supervisor>,
    deeplink: tauri::State<'_, DeeplinkStatus>,
) -> AppStatus {
    status_payload(
        crate::window_state::status_value(&window, &maximized),
        backend.view(),
        deeplink.inner().clone(),
    )
}

/// Respawn the sidecar, re-run the ready probe and return the new state.
/// Runs off the UI thread; the probe has its own supervisor-owned deadline.
#[tauri::command]
pub async fn backend_retry(app: tauri::AppHandle) -> Result<AppStatus, String> {
    tauri::async_runtime::spawn_blocking(move || {
        use tauri::Manager;
        let supervisor = app.state::<crate::backend::Supervisor>();
        supervisor.retry(&app);
        let maximized = match app.get_webview_window("main") {
            Some(window) => {
                let state = app.state::<crate::window_state::WindowState>();
                crate::window_state::status_value(&window, &state)
            }
            None => None,
        };
        let deeplink = app.state::<DeeplinkStatus>().inner().clone();
        status_payload(maximized, supervisor.view(), deeplink)
    })
    .await
    .map_err(|error| format!("backend retry did not complete: {error:?}"))
}

// -- the service's status ------------------------------------------------------

/// RomM's patch formats change only when RomM itself does.
const PATCHER_TTL: Duration = Duration::from_secs(3600);

/// What the status says about this run of the app.
#[derive(Default)]
pub struct Facts {
    /// The version the last run was; empty after a fresh install.
    previous_version: String,
    started: f64,
    patcher: Mutex<HashMap<String, (Instant, Value)>>,
}

impl Facts {
    /// Note which version ran last, and that this one has now.
    pub fn at_start(config: &ConfigStore) -> Self {
        let version = env!("ROMMARCADE_VERSION");
        let previous = or_empty(config.get().pointer("/ui/last_seen_version"));
        if previous != version {
            if let Err(error) = config.update(&json!({"ui": {"last_seen_version": version}})) {
                println!("rommarcade: could not note the version: {}", error.0);
            }
        }
        let now = SystemTime::now().duration_since(UNIX_EPOCH);
        Facts {
            previous_version: previous,
            started: now.unwrap_or_default().as_secs_f64(),
            patcher: Mutex::default(),
        }
    }

    /// The patch formats the server can apply.
    fn patcher(&self, core: &CoreState, reachable: bool) -> Value {
        let server = active_server_id(core.status.config());
        let keep = || self.patcher.lock().unwrap_or_else(PoisonError::into_inner);
        if let Some((at, answer)) = keep().get(&server) {
            if at.elapsed() < PATCHER_TTL {
                return answer.clone();
            }
        }
        let none = json!({"extensions": []});
        if !reachable {
            return none;
        }
        let client = active_client(core.status.config()).ok();
        let Some(beat) = client.and_then(|client| client.heartbeat().ok()) else {
            return none;
        };
        let listed = beat["ROM_PATCHER"]["SUPPORTED_EXTENSIONS"].as_array();
        let names = listed.into_iter().flatten().filter_map(Value::as_str);
        let mut names: Vec<_> = names.filter(|name| !name.is_empty()).collect();
        names.sort_unstable();
        names.dedup();
        let answer = json!({"extensions": names});
        keep().insert(server, (Instant::now(), answer.clone()));
        answer
    }
}

/// `GET /api/status`.  `window` and `deeplink` are the shell's own answers.
pub fn status_from(core: &CoreState, fresh: bool, window: Value, deeplink: Value) -> Value {
    let store = core.status.config();
    let config = store.get();
    let (version, build) = (env!("ROMMARCADE_VERSION"), env!("ROMMARCADE_BUILD"));
    let mut out = core.status.status_base(version, build, "tauri");
    let emulation = emulation_status_from(&core.native, store);
    let mut controller = controllers_payload(&core.status, false);
    if let Some(rows) = controller.as_object_mut() {
        rows.remove("controllers");
    }
    let supported = emulation["provider"] == "emulibrary";
    let saves = &config["save_sync"];
    let mut sync = json!({
        "enabled": supported && saves["enabled"] != false,
        "play_gate": saves["play_gate"] != false,
        "conflicts": saves["conflicts"],
        "provider": emulation["provider"],
        "supported": supported,
    });
    if !supported {
        sync["reason"] = emulation["reason"].clone();
    }
    let tier = hardware::effective_tier(&or_empty(config.pointer("/hardware/tier")));
    let jobs = core.downloads.list();
    let moving = ["queued", "downloading", "extracting"];
    let moving = jobs.iter().filter(|job| {
        job["status"]
            .as_str()
            .is_some_and(|at| moving.contains(&at))
    });
    let reachable = out["server"]["reachable"] == true;
    for (key, value) in [
        ("window", window),
        ("deeplink", deeplink),
        // The page reads the pads itself in this shell.
        ("pad", json!({"bridge": false, "pads": 0})),
        ("controller", controller),
        ("game_session", core.play.session()),
        ("jukebox", audio::check(fresh)),
        ("emulation", emulation),
        ("emulator_updates", core.emulation.updates.summary()),
        ("patcher", core.facts.patcher(core, reachable)),
        ("save_sync", sync),
        ("update", core.updates.snapshot()),
        ("previous_version", json!(core.facts.previous_version)),
        (
            "hardware",
            json!({
                "tier": tier,
                "detected": hardware::detect_tier(),
                "label": hardware::label(tier),
            }),
        ),
        ("started", json!(core.facts.started)),
        ("downloads", json!(moving.count())),
    ] {
        out[key] = value;
    }
    for (name, state) in core.operator.both_states(store) {
        out[name] = state;
    }
    out
}

#[tauri::command]
pub async fn core_status(
    window: tauri::WebviewWindow,
    maximized: tauri::State<'_, crate::window_state::WindowState>,
    link: tauri::State<'_, DeeplinkStatus>,
    core: tauri::State<'_, Arc<CoreState>>,
    fresh: bool,
) -> Result<Value, CommandError> {
    let shell = json!({
        "frameless": true,
        "movable": true,
        "controls": true,
        "maximized": crate::window_state::status_value(&window, &maximized).unwrap_or(false),
        "fullscreen": window.is_fullscreen().unwrap_or(false),
    });
    let link = json!(link.inner());
    away(core, move |core| Ok(status_from(core, fresh, shell, link))).await
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::Path;

    fn absent() -> BackendView {
        BackendView::absent()
    }

    #[test]
    fn app_status_reports_the_build_and_tauri_runtime() {
        let status = status_payload(None, absent(), DeeplinkStatus::default());
        assert_eq!(status.runtime, "tauri");
        let parts: Vec<&str> = status.version.split('.').collect();
        assert_eq!(
            parts.len(),
            3,
            "version should be x.y.z: {}",
            status.version
        );
        assert!(
            parts
                .iter()
                .all(|part| !part.is_empty() && part.chars().all(|c| c.is_ascii_digit())),
            "version should be numeric: {}",
            status.version
        );
        assert!(
            status.build.is_empty()
                || (status.build.len() >= 7 && status.build.chars().all(|c| c.is_ascii_hexdigit())),
            "build should be empty or a short hex sha: {}",
            status.build
        );
    }

    #[test]
    fn an_unknown_maximized_state_is_reported_as_none_not_false() {
        // Null rather than false: false would let the boot frame paint Maximize
        // while the window manager is about to maximize the window.
        assert_eq!(
            status_payload(None, absent(), DeeplinkStatus::default()).maximized,
            None
        );
        assert_eq!(
            status_payload(Some(true), absent(), DeeplinkStatus::default()).maximized,
            Some(true)
        );
        let json =
            serde_json::to_string(&status_payload(None, absent(), DeeplinkStatus::default()))
                .unwrap();
        assert!(json.contains("\"maximized\":null"), "{json}");
    }

    #[test]
    fn app_status_carries_the_backend_fields() {
        let absent_json =
            serde_json::to_string(&status_payload(None, absent(), DeeplinkStatus::default()))
                .unwrap();
        assert!(
            absent_json.contains("\"backend\":\"absent\""),
            "{absent_json}"
        );
        assert!(
            absent_json.contains("\"backend_error\":null"),
            "{absent_json}"
        );
        assert!(absent_json.contains("\"log_path\":null"), "{absent_json}");

        let failed = BackendView {
            backend: "bundled".to_string(),
            backend_error: Some("sidecar exited with code 1".to_string()),
            log_path: Some("/tmp/app.log".to_string()),
        };
        let failed_json =
            serde_json::to_string(&status_payload(None, failed, DeeplinkStatus::default()))
                .unwrap();
        assert!(
            failed_json.contains("\"backend\":\"bundled\""),
            "{failed_json}"
        );
        assert!(
            failed_json.contains("\"backend_error\":\"sidecar exited with code 1\""),
            "{failed_json}"
        );
        assert!(
            failed_json.contains("\"log_path\":\"/tmp/app.log\""),
            "{failed_json}"
        );
    }

    #[test]
    fn app_status_carries_the_deeplink_state() {
        let ok_json = serde_json::to_string(&status_payload(
            None,
            absent(),
            DeeplinkStatus::registered(),
        ))
        .unwrap();
        assert!(
            ok_json.contains("\"deeplink\":{\"registered\":true,\"error\":null}"),
            "{ok_json}"
        );
        let failed = status_payload(
            None,
            absent(),
            DeeplinkStatus::failed("xdg-mime failed".to_string()),
        );
        let failed_json = serde_json::to_string(&failed).unwrap();
        assert!(
            failed_json
                .contains("\"deeplink\":{\"registered\":false,\"error\":\"xdg-mime failed\"}"),
            "{failed_json}"
        );
    }

    #[test]
    fn native_resources_exist_on_disk() {
        let native = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("..")
            .join("rommarcade")
            .join("native");
        for library in NATIVE_LIBRARIES {
            let name = library.trim_start_matches("native/");
            assert!(
                native.join(name).is_file(),
                "bundled resource is missing: {}",
                native.join(name).display()
            );
        }
    }

    #[test]
    fn the_service_status_has_every_section_the_page_reads() {
        use crate::commands::core::tests::{core_for, temp_dir};
        let dir = temp_dir("status");
        let core = core_for(&dir, "http://127.0.0.1:1");
        let window = json!({"fullscreen": true});
        let status = status_from(&core, false, window, json!({"registered": true}));
        assert_eq!(status["runtime"], "tauri");
        assert_eq!(status["window"]["fullscreen"], true);
        assert_eq!(status["server"]["reachable"], false);
        assert_eq!(status["patcher"], json!({"extensions": []}));
        assert_eq!(status["game_session"], json!({"active": false}));
        assert_eq!(status["lock"], status["kiosk"]);
        assert_eq!(status["lock"]["authorized"], false);
        assert!(status["controller"].get("controllers").is_none());
        assert!(status["jukebox"]["ready"].is_boolean());
        let _ = std::fs::remove_dir_all(dir);
    }

    #[test]
    fn the_last_version_is_told_once() {
        let dir = crate::commands::core::tests::temp_dir("status-version");
        let config = ConfigStore::new(Some(dir.join("config.json")));
        let seen = json!({"ui": {"last_seen_version": "0.1.0"}});
        config.update(&seen).unwrap();
        assert_eq!(Facts::at_start(&config).previous_version, "0.1.0");
        let now = env!("ROMMARCADE_VERSION");
        assert_eq!(Facts::at_start(&config).previous_version, now);
        std::fs::remove_dir_all(dir).unwrap();
    }
}
