//! Android: start an emulator with an intent, and keep the games where
//! emulators can read them.
//!
//! The Rust core cannot call `startActivity` itself, so a small Kotlin plugin
//! (`gen/android/.../LaunchPlugin.kt`) does it.  Games are kept in shared
//! storage, `/storage/emulated/0/RomMArcade`, because RetroArch opens a game
//! by file path and cannot read another app's private folder; the other
//! emulators get a `content://` link to the same file, granted for the launch.

use std::path::{Path, PathBuf};
use std::sync::OnceLock;

use serde_json::{json, Value};
use tauri::plugin::{Builder, PluginHandle, TauriPlugin};
use tauri::Wry;

static LAUNCHER: OnceLock<PluginHandle<Wry>> = OnceLock::new();

/// The plugin that loads `LaunchPlugin.kt` when the app starts.
pub fn plugin() -> TauriPlugin<Wry> {
    Builder::new("rmlaunch")
        .setup(|_app, api| {
            let handle = api.register_android_plugin("com.rommarcade.app", "LaunchPlugin")?;
            let _ = LAUNCHER.set(handle);
            Ok(())
        })
        .build()
}

fn call(command: &str, payload: Value) -> Result<Value, String> {
    let launcher = LAUNCHER
        .get()
        .ok_or("The Android launcher is not ready yet.")?;
    launcher
        .run_mobile_plugin::<Value>(command, payload)
        .map_err(|error| error.to_string())
}

/// Start the intent an EmuLibrary launch plan carries.
pub fn start_intent(intent: &Value) -> Result<(), String> {
    call("startIntent", intent.clone()).map(|_| ())
}

/// A core RetroArch's Play Store build lacks, by its own module list; None
/// when it has the core, or when this is not that build (the website builds
/// keep cores where no other app can look).
pub fn missing_retroarch_core(package: &str, core: &str) -> Option<String> {
    if package != "com.retroarch" || core.is_empty() {
        return None;
    }
    let answer = call("installedModules", json!({"package": package})).ok()?;
    let modules: Vec<&str> = answer["modules"]
        .as_array()?
        .iter()
        .filter_map(Value::as_str)
        .collect();
    let module = core.replace('-', "_");
    (!modules.contains(&module.as_str())).then_some(module)
}

/// Open another app at its own start screen.
pub fn open_app(package: &str) -> Result<(), String> {
    call("openApp", json!({"package": package})).map(|_| ())
}

/// Whether the app may write to shared storage outside its own folders.
pub fn storage_granted() -> bool {
    call("storageAccess", json!({}))
        .map(|answer| answer["granted"] == true)
        .unwrap_or(false)
}

/// Send the player to the "All files access" page for RomMArcade.
pub fn ask_storage() {
    if let Err(error) = call("askStorageAccess", json!({})) {
        eprintln!("rommarcade: could not open All files access: {error}");
    }
}

/// Shared storage, as Android names it to apps.
pub fn shared_storage() -> PathBuf {
    std::env::var_os("EXTERNAL_STORAGE")
        .filter(|value| !value.is_empty())
        .map_or_else(|| PathBuf::from("/storage/emulated/0"), PathBuf::from)
}

/// Where games, BIOS files and saves live on a phone.
pub fn library_root() -> PathBuf {
    shared_storage().join("RomMArcade")
}

/// The `content://` link the app's FileProvider gives `file`, which must be in
/// shared storage (its `external-path` root, named `my_images`).
pub fn content_uri(file: &Path) -> Option<String> {
    let relative = file.strip_prefix(shared_storage()).ok()?;
    let mut uri = String::from("content://com.rommarcade.app.fileprovider/my_images");
    for part in relative.components() {
        uri.push('/');
        uri.push_str(&encode(&part.as_os_str().to_string_lossy()));
    }
    Some(uri)
}

/// Android's `Uri.encode`: everything but letters, digits and `_-!.~'()*`.
fn encode(text: &str) -> String {
    let mut out = String::new();
    for byte in text.bytes() {
        if byte.is_ascii_alphanumeric() || b"_-!.~'()*".contains(&byte) {
            out.push(byte as char);
        } else {
            out.push_str(&format!("%{byte:02X}"));
        }
    }
    out
}

/// Whether `path` is in shared storage, where other apps can read it.  The
/// app's own folder has two names (`/data/data/<id>` and `/data/user/0/<id>`),
/// so the test is for shared storage, never for one of those.
pub fn is_shared(path: &Path) -> bool {
    path.starts_with(shared_storage())
        || path.starts_with("/storage")
        || path.starts_with("/sdcard")
}

/// Copy a game from the app's private folder into the shared library, keeping
/// its path under `roms/`; a game already in shared storage stays put.  The
/// original is removed only once the copy is whole.
pub fn into_shared(file: &Path, roms_root: &Path) -> std::io::Result<PathBuf> {
    use std::io::{Error, ErrorKind};
    if is_shared(file) {
        return Ok(file.to_path_buf());
    }
    if !is_shared(roms_root) {
        return Err(Error::other(format!(
            "the games folder {} is not in shared storage",
            roms_root.display()
        )));
    }
    if !file.exists() {
        return Err(Error::new(
            ErrorKind::NotFound,
            format!("{} is missing", file.display()),
        ));
    }
    let text = file.to_string_lossy();
    let relative = text.split_once("/roms/").map_or_else(
        || file.file_name().map(PathBuf::from).unwrap_or_default(),
        |(_, rest)| PathBuf::from(rest),
    );
    let target = roms_root.join(relative);
    if let Some(folder) = target.parent() {
        std::fs::create_dir_all(folder)?;
    }
    if file.is_dir() {
        copy_tree(file, &target)?;
        std::fs::remove_dir_all(file)?;
    } else {
        let partial = target.with_extension("rommarcade-part");
        let copied = std::fs::copy(file, &partial)?;
        if copied != std::fs::metadata(file)?.len() {
            let _ = std::fs::remove_file(&partial);
            return Err(Error::other("the copy came out short"));
        }
        std::fs::rename(&partial, &target)?;
        std::fs::remove_file(file)?;
    }
    Ok(target)
}

fn copy_tree(from: &Path, to: &Path) -> std::io::Result<()> {
    std::fs::create_dir_all(to)?;
    for entry in std::fs::read_dir(from)? {
        let entry = entry?;
        let target = to.join(entry.file_name());
        if entry.file_type()?.is_dir() {
            copy_tree(&entry.path(), &target)?;
        } else {
            std::fs::copy(entry.path(), target)?;
        }
    }
    Ok(())
}
