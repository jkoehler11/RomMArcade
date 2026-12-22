//! Lazy, shared handle to the bundled EmuLibrary native core (Phase 6 of #264).

use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, OnceLock};

use serde_json::{json, Value};

use super::emulibrary::{EmuLibrary, EmuLibraryError};
use crate::domain::paths;

/// The shared native core.  The resource directory is published from the
/// Tauri `setup` hook; the library is opened on the first emulation call that
/// needs it, so a failed load is remembered and reported, not retried per
/// request.
#[derive(Default)]
pub struct NativeService {
    resource_dir: Mutex<Option<PathBuf>>,
    data_dir: Mutex<Option<PathBuf>>,
    regions: OnceLock<Arc<HashMap<String, String>>>,
    opened: OnceLock<Result<Arc<EmuLibrary>, String>>,
    #[cfg(target_os = "android")]
    cores_told: Mutex<Option<std::time::Instant>>,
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

    /// Where the bundled EmuLibrary catalogue data lives, once the library has
    /// been resolved.
    pub fn data_dir(&self) -> Option<PathBuf> {
        self.data_dir.lock().ok()?.clone()
    }

    /// The BIOS catalogue's regions, keyed `platform/file name` in lowercase.
    /// The native scan does not carry a region yet, so the app reads the same
    /// `bios.json` the catalogue came from.
    pub fn bios_regions(&self) -> Arc<HashMap<String, String>> {
        if let Some(cache) = self.regions.get() {
            return cache.clone();
        }
        if self.data_dir().is_none() {
            let _ = self.emulibrary();
        }
        let loaded = self
            .data_dir()
            .map(|dir| bios_regions_from(&dir.join("bios.json")))
            .unwrap_or_default();
        self.regions.get_or_init(|| Arc::new(loaded)).clone()
    }

    pub fn bios_region(&self, platform: &str, name: &str) -> Option<String> {
        let key = format!(
            "{}/{}",
            platform.trim().to_lowercase(),
            name.trim().to_lowercase()
        );
        self.bios_regions().get(&key).cloned()
    }

    /// Every catalogue file of one platform, lowercased, with its region.
    pub fn platform_bios_regions(&self, platform: &str) -> HashMap<String, String> {
        let prefix = format!("{}/", platform.trim().to_lowercase());
        self.bios_regions()
            .iter()
            .filter_map(|(key, region)| {
                key.strip_prefix(&prefix)
                    .map(|name| (name.to_string(), region.clone()))
            })
            .collect()
    }

    pub fn emulibrary(&self) -> Result<Arc<EmuLibrary>, EmuLibraryError> {
        let resource = self.resource_dir.lock().ok().and_then(|slot| slot.clone());
        let opened = self.opened.get_or_init(|| {
            self.open_once(resource.as_deref())
                .map(Arc::new)
                .map_err(|e| e.message)
        });
        match opened {
            Ok(core) => {
                #[cfg(target_os = "android")]
                self.tell_cores(core);
                Ok(core.clone())
            }
            Err(message) => Err(EmuLibraryError::new(message.clone())),
        }
    }

    /// A core can be added in RetroArch at any time, and only this app can ask
    /// Android which are there: tell the library, at most every two seconds.
    #[cfg(target_os = "android")]
    fn tell_cores(&self, core: &EmuLibrary) {
        let Ok(mut told) = self.cores_told.lock() else {
            return;
        };
        if told.is_some_and(|at| at.elapsed() < std::time::Duration::from_secs(2)) {
            return;
        }
        *told = Some(std::time::Instant::now());
        if let Err(error) = core.call("android.cores", &crate::android::installed_cores()) {
            eprintln!(
                "rommarcade: could not pass on RetroArch's cores: {}",
                error.message
            );
        }
    }

    fn open_once(&self, resource_dir: Option<&Path>) -> Result<EmuLibrary, EmuLibraryError> {
        let (library, data_dir) = resolve_native(resource_dir)?;
        if let Ok(mut slot) = self.data_dir.lock() {
            if slot.is_none() {
                *slot = Some(data_dir.clone());
            }
        }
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

/// `android.cores` for the add-on modules of `com.retroarch`, or for none when
/// it is not installed.  The Play Store always delivers an app in modules (its
/// language, its processor), so a build with none is another one (F-Droid's),
/// which keeps its cores where no other app can look.
#[cfg(any(target_os = "android", test))]
pub fn retroarch_build(modules: Option<&[&str]>) -> Value {
    let Some(modules) = modules else {
        return json!({"packages": {}});
    };
    let cores: Vec<&str> = modules
        .iter()
        .filter(|name| !name.contains(".config."))
        .filter_map(|name| name.strip_prefix("core_"))
        .collect();
    json!({"packages": {"com.retroarch": {"store": !modules.is_empty(), "cores": cores}}})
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

/// Read the region of every BIOS file in the bundled catalogue.  Names and
/// aliases both resolve, so a file matched under either spelling gets its
/// region.
fn bios_regions_from(path: &Path) -> HashMap<String, String> {
    let mut regions = HashMap::new();
    let Ok(text) = fs::read_to_string(path) else {
        return regions;
    };
    let Ok(data) = serde_json::from_str::<Value>(&text) else {
        return regions;
    };
    let groups = data.get("groups").and_then(Value::as_array);
    for group in groups.into_iter().flatten() {
        let platform = group
            .get("platform")
            .and_then(Value::as_str)
            .unwrap_or("")
            .trim()
            .to_lowercase();
        if platform.is_empty() {
            continue;
        }
        let files = group.get("files").and_then(Value::as_array);
        for file in files.into_iter().flatten() {
            let Some(region) = file
                .get("region")
                .and_then(Value::as_str)
                .map(str::trim)
                .filter(|region| !region.is_empty())
            else {
                continue;
            };
            let names = file.get("name").and_then(Value::as_str).into_iter();
            let aliases = file
                .get("aliases")
                .and_then(Value::as_array)
                .into_iter()
                .flatten()
                .filter_map(Value::as_str);
            for entry in names.chain(aliases) {
                let entry = entry.trim().to_lowercase();
                if !entry.is_empty() {
                    regions.insert(format!("{platform}/{entry}"), region.to_string());
                }
            }
        }
    }
    regions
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
            // RomMArcade.app/Contents/MacOS, with the resources beside it.
            #[cfg(target_os = "macos")]
            directories.push(folder.join("..").join("Resources").join("native"));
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_the_store_build_of_retroarch_shows_its_cores() {
        let store = retroarch_build(Some(&[
            "config.arm64_v8a",
            "core_snes9x",
            "core_snes9x.config.arm64_v8a",
        ]));
        assert_eq!(
            store["packages"]["com.retroarch"],
            json!({"store": true, "cores": ["snes9x"]})
        );
        // Installed from the store, no core added yet.
        let bare = retroarch_build(Some(&["config.arm64_v8a"]));
        assert_eq!(
            bare["packages"]["com.retroarch"],
            json!({"store": true, "cores": []})
        );
        // F-Droid's has no modules: its cores are unknown, not missing.
        let other = retroarch_build(Some(&[]));
        assert_eq!(other["packages"]["com.retroarch"]["store"], false);
        assert_eq!(retroarch_build(None), json!({"packages": {}}));
    }

    #[test]
    fn the_bundled_catalogue_names_each_region() {
        let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../rommarcade/native/bios.json");
        let regions = bios_regions_from(&path);
        assert_eq!(
            regions.get("psx/scph5501.bin").map(String::as_str),
            Some("US")
        );
        assert_eq!(
            regions.get("psx/scph5500.bin").map(String::as_str),
            Some("JP")
        );
        assert_eq!(regions.get("psx/not-a-bios.bin"), None);
    }
}
