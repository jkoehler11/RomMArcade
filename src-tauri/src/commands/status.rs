use serde::{Deserialize, Serialize};

use crate::backend::BackendView;
use crate::deeplink::DeeplinkStatus;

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
}
