use serde::{Deserialize, Serialize};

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
}

/// The status value, split out from the command so tests can call it without a
/// Tauri runtime.
pub fn status_payload(maximized: Option<bool>) -> AppStatus {
    AppStatus {
        version: env!("ROMMARCADE_VERSION").to_string(),
        build: env!("ROMMARCADE_BUILD").to_string(),
        runtime: "tauri".to_string(),
        maximized,
    }
}

#[tauri::command]
pub fn app_status(
    window: tauri::WebviewWindow,
    state: tauri::State<'_, crate::window_state::WindowState>,
) -> AppStatus {
    status_payload(crate::window_state::status_value(&window, &state))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::Path;

    #[test]
    fn app_status_reports_the_build_and_tauri_runtime() {
        let status = status_payload(None);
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
        assert_eq!(status_payload(None).maximized, None);
        assert_eq!(status_payload(Some(true)).maximized, Some(true));
        let json = serde_json::to_string(&status_payload(None)).unwrap();
        assert!(json.contains("\"maximized\":null"), "{json}");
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
