//! Lazy, shared handle to the bundled EmuLibrary native core (Phase 6 of #264).

use std::fs;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, OnceLock};

use serde_json::json;

use super::emulibrary::{EmuLibrary, EmuLibraryError};
use crate::domain::paths;

/// The shared native core.  The resource directory is published from the
/// Tauri `setup` hook; the library is opened on the first emulation call that
/// needs it, so a failed load is remembered and reported, not retried per
/// request.
#[derive(Default)]
pub struct NativeService {
    resource_dir: Mutex<Option<PathBuf>>,
    opened: OnceLock<Result<Arc<EmuLibrary>, String>>,
}

impl NativeService {
    pub fn new() -> Self {
        NativeService::default()
    }

    pub fn set_resource_dir(&self, dir: PathBuf) {
        if let Ok(mut slot) = self.resource_dir.lock() {
            if slot.is_none() {
                *slot = Some(dir);
            }
        }
    }

    pub fn resource_dir(&self) -> Option<PathBuf> {
        self.resource_dir.lock().ok()?.clone()
    }

    pub fn emulibrary(&self) -> Result<Arc<EmuLibrary>, EmuLibraryError> {
        let resource = self.resource_dir.lock().ok().and_then(|slot| slot.clone());
        let opened = self.opened.get_or_init(|| {
            self.open_once(resource.as_deref())
                .map(Arc::new)
                .map_err(|e| e.message)
        });
        match opened {
            Ok(core) => Ok(core.clone()),
            Err(message) => Err(EmuLibraryError::new(message.clone())),
        }
    }

    fn open_once(&self, resource_dir: Option<&Path>) -> Result<EmuLibrary, EmuLibraryError> {
        let (library, data_dir) = resolve_native(resource_dir)?;
        let home = home_dir();
        let state_dir = paths::data_dir().join("emulibrary");
        fs::create_dir_all(&state_dir).map_err(|error| {
            EmuLibraryError::new(format!(
                "Could not create the EmuLibrary state folder {}: {error}",
                state_dir.display()
            ))
        })?;
        let config = json!({
            "home": home.to_string_lossy(),
            "data_dir": data_dir.to_string_lossy(),
            "config_file": home.join(".config").join("emulibrary").join("config.json").to_string_lossy(),
            "state_dir": state_dir.to_string_lossy(),
        });
        let core = EmuLibrary::load(&library, &config)?;
        #[cfg(target_os = "android")]
        phone_library(&core, &home);
        Ok(core)
    }
}

/// On a phone the library defaults to shared storage, where emulators can
/// read the games, not to the app's private folder under `home`.  A root the
/// player chose elsewhere is left alone.
#[cfg(target_os = "android")]
fn phone_library(core: &EmuLibrary, home: &Path) {
    let Ok(layout) = core.call("layout", &json!({})) else {
        return;
    };
    let _ = home;
    let root = layout["root"].as_str().unwrap_or_default();
    if !root.is_empty() && crate::android::is_shared(Path::new(root)) {
        return;
    }
    let root = crate::android::library_root();
    let request = json!({"preset": "custom", "root": root.to_string_lossy(), "create": false});
    if let Err(error) = core.call("layout.set", &request) {
        eprintln!(
            "rommarcade: could not move the library to {}: {}",
            root.display(),
            error.message
        );
    }
}

pub fn home_dir() -> PathBuf {
    std::env::var_os("HOME")
        .filter(|value| !value.is_empty())
        .or_else(|| std::env::var_os("USERPROFILE").filter(|value| !value.is_empty()))
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."))
}

#[cfg(not(target_os = "android"))]
fn library_name() -> &'static str {
    if cfg!(target_os = "windows") {
        "emulibrary.dll"
    } else if cfg!(target_os = "macos") {
        "libemulibrary.dylib"
    } else {
        "libemulibrary.so"
    }
}

#[cfg(not(target_os = "android"))]
fn arch_subdir() -> Option<&'static str> {
    if cfg!(target_os = "linux") && cfg!(target_arch = "aarch64") {
        Some("linux-aarch64")
    } else {
        None
    }
}

/// Find the bundled library and its catalogue data directory.
///
/// An explicit `EMULIBRARY_NATIVE_LIB` wins (with `EMULIBRARY_DATA_DIR` or its
/// own folder as the data directory).  Otherwise the Tauri resource directory
/// is tried first, then folders beside the executable, then the source tree
/// for a development run.
pub fn resolve_native(resource_dir: Option<&Path>) -> Result<(PathBuf, PathBuf), EmuLibraryError> {
    #[cfg(target_os = "android")]
    let found = {
        let _ = resource_dir;
        android::native()
    };
    #[cfg(not(target_os = "android"))]
    let found = resolve_desktop(resource_dir);
    found
}

/// The Android app carries EmuLibrary in the APK's own library folder, where
/// the system loader finds it by name, and its catalogue inside this build:
/// files packed in an APK cannot be opened as files, so they are written to
/// the app's storage the first time a version runs.
#[cfg(target_os = "android")]
mod android {
    use super::EmuLibraryError;
    use crate::domain::paths;
    use std::path::PathBuf;

    macro_rules! data {
        ($name:literal) => {
            (
                $name,
                include_bytes!(concat!(
                    env!("CARGO_MANIFEST_DIR"),
                    "/../rommarcade/native/",
                    $name
                ))
                .as_slice(),
            )
        };
    }

    const DATA: [(&str, &[u8]); 6] = [
        data!("bios.json"),
        data!("catalog.json"),
        data!("configs.json"),
        data!("devices.json"),
        data!("launch.json"),
        data!("os.json"),
    ];

    pub(super) fn native() -> Result<(PathBuf, PathBuf), EmuLibraryError> {
        let folder = paths::data_dir().join("native");
        std::fs::create_dir_all(&folder).map_err(|error| {
            EmuLibraryError::new(format!("could not create {}: {error}", folder.display()))
        })?;
        for (name, bytes) in DATA {
            let path = folder.join(name);
            if std::fs::read(&path).ok().as_deref() == Some(bytes) {
                continue;
            }
            std::fs::write(&path, bytes).map_err(|error| {
                EmuLibraryError::new(format!("could not write {}: {error}", path.display()))
            })?;
        }
        Ok((PathBuf::from("libemulibrary.so"), folder))
    }
}

#[cfg(not(target_os = "android"))]
fn resolve_desktop(resource_dir: Option<&Path>) -> Result<(PathBuf, PathBuf), EmuLibraryError> {
    let name = library_name();
    if let Some(explicit) = std::env::var_os("EMULIBRARY_NATIVE_LIB")
        .filter(|value| !value.is_empty())
        .map(PathBuf::from)
    {
        if explicit.is_file() {
            let data = std::env::var_os("EMULIBRARY_DATA_DIR")
                .filter(|value| !value.is_empty())
                .map(PathBuf::from)
                .or_else(|| explicit.parent().map(Path::to_path_buf))
                .unwrap_or_else(|| PathBuf::from("."));
            if data.join("catalog.json").is_file() {
                return Ok((explicit, data));
            }
            return Err(EmuLibraryError::new(format!(
                "EmuLibrary catalogue data is missing at {}",
                data.display()
            )));
        }
    }

    let mut directories: Vec<PathBuf> = Vec::new();
    if let Some(resource) = resource_dir {
        directories.push(resource.join("native"));
    }
    if let Ok(executable) = std::env::current_exe() {
        if let Some(folder) = executable.parent() {
            directories.push(folder.join("native"));
            directories.push(folder.join("resources").join("native"));
            directories.push(
                folder
                    .join("..")
                    .join("lib")
                    .join("RomMArcade")
                    .join("native"),
            );
            directories.push(folder.join("..").join("native"));
        }
    }
    directories.push(
        Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("..")
            .join("rommarcade")
            .join("native"),
    );

    let mut seen = std::collections::HashSet::new();
    for directory in directories {
        if !seen.insert(directory.clone()) {
            continue;
        }
        let flat = directory.join(name);
        let arched = arch_subdir().map(|sub| directory.join(sub).join(name));
        let library = arched
            .filter(|candidate| candidate.is_file())
            .unwrap_or(flat);
        if library.is_file() {
            if directory.join("catalog.json").is_file() {
                return Ok((library, directory));
            }
            return Err(EmuLibraryError::new(format!(
                "EmuLibrary catalogue data is missing at {}",
                directory.display()
            )));
        }
    }
    Err(EmuLibraryError::new(format!(
        "native EmuLibrary library was not found ({name})"
    )))
}
