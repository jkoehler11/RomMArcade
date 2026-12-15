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
}

/// The status value, split out from the command so tests can call it without a
/// Tauri runtime.
pub fn status_payload() -> AppStatus {
    AppStatus {
        version: env!("ROMMARCADE_VERSION").to_string(),
        build: env!("ROMMARCADE_BUILD").to_string(),
        runtime: "tauri".to_string(),
    }
}

#[tauri::command]
pub fn app_status() -> AppStatus {
    status_payload()
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::Path;

    #[test]
    fn app_status_reports_the_build_and_tauri_runtime() {
        let status = app_status();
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
