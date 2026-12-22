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
    // An emulator that cannot be told which game: open it at its own list.
    if intent["open_app"] == true {
        return open_app(intent["package"].as_str().unwrap_or_default());
    }
    call("startIntent", intent.clone()).map(|_| ())
}

/// What RetroArch's Play Store build has of a core.
pub enum RetroArchCore {
    /// Not that build, or its modules could not be read: launch as planned.
    Unknown,
    /// Installed, under this core name (the core itself, or a build of it such
    /// as `mupen64plus_next_gles3` for `mupen64plus_next`).
    Installed(String),
    /// Not installed; the name to download.
    Missing(String),
}

/// The Play Store build installs each core as an add-on module named
/// `core_<core>`, which Android shows other apps.  The website builds keep
/// cores where no other app can look, so for them the answer is Unknown.
pub fn retroarch_core(package: &str, core: &str) -> RetroArchCore {
    if package != "com.retroarch" || core.is_empty() {
        return RetroArchCore::Unknown;
    }
    let told = installed_cores();
    let build = &told["packages"][package];
    if build["store"] != true {
        return RetroArchCore::Unknown;
    }
    let cores: Vec<&str> = build["cores"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .collect();
    pick_core(&cores, &core.replace('-', "_"))
}

/// What EmuLibrary's `android.cores` takes: the libretro cores Android shows
/// this app, which is those of RetroArch's Play Store build, and the emulators
/// that are installed now.
pub fn installed_cores() -> Value {
    let modules = call("installedModules", json!({"package": "com.retroarch"}))
        .ok()
        .and_then(|answer| answer["modules"].as_array().cloned());
    let modules = modules
        .as_ref()
        .map(|rows| rows.iter().filter_map(Value::as_str).collect::<Vec<&str>>());
    let mut told = crate::native::service::retroarch_build(modules.as_deref());
    // The environment has the list from when the app started.
    if let Ok(answer) = call("installedEmulators", json!({})) {
        if answer["packages"].is_array() {
            told["installed"] = answer["packages"].clone();
        }
    }
    told
}

/// The installed core for `wanted`: itself, else a build of it named
/// `<wanted>_<variant>` (RetroArch's Play build ships `mupen64plus_next_gles3`).
fn pick_core(installed: &[&str], wanted: &str) -> RetroArchCore {
    if installed.contains(&wanted) {
        return RetroArchCore::Installed(wanted.to_string());
    }
    let prefix = format!("{wanted}_");
    match installed.iter().find(|name| name.starts_with(&prefix)) {
        Some(variant) => RetroArchCore::Installed((*variant).to_string()),
        None => RetroArchCore::Missing(wanted.to_string()),
    }
}

/// Open another app at its own start screen.
pub fn open_app(package: &str) -> Result<(), String> {
    call("openApp", json!({"package": package})).map(|_| ())
}

/// Open a web page or store listing in the browser or Play Store.
pub fn open_url(url: &str) -> Result<(), String> {
    if !url.starts_with("https://") && !url.starts_with("http://") {
        return Err("Only web links can be opened.".into());
    }
    call("openUrl", json!({"url": url})).map(|_| ())
}

/// Whether Android lets RomMArcade reach devices on this network; `ask` shows
/// its question first and waits for the answer.
pub fn local_network(ask: bool) -> bool {
    // A plugin that did not answer must not block a phone that is allowed.
    call("localNetwork", json!({"ask": ask})).map_or(true, |answer| answer["granted"] != false)
}

/// Open the TV's keyboard for the page's focused text field.
pub fn show_keyboard() -> Result<(), String> {
    call("showKeyboard", json!({})).map(|_| ())
}

/// Put the app away and show the TV's home screen.
pub fn leave() -> Result<(), String> {
    call("leaveApp", json!({})).map(|_| ())
}

/// Whether Android lets RomMArcade install apps: its own update, or an emulator
/// on a TV.  When it does not, this opens the setting that allows it.
pub fn may_install() -> Result<(), String> {
    if call("mayInstall", json!({}))?["allowed"] == true {
        return Ok(());
    }
    if crate::is_tv() {
        // Android 11 closes an app whose permission to install changes.
        return Err("Android doesn't let RomMArcade install apps yet, so nothing was downloaded. Turn on RomMArcade on the page that opened. The TV may close RomMArcade when you do: open it again and press Install once more.".into());
    }
    Err("Android doesn't let RomMArcade install apps yet, so nothing was downloaded. Turn on Allow from this source on the page that opened, then try again.".into())
}

/// Install the APK of `package`, or an update of RomMArcade when it is empty;
/// Android then closes the app when it works.
pub fn install_apk(file: &Path, package: &str) -> Result<(), String> {
    call("installApk", json!({"path": file, "package": package})).map(|_| ())
}

/// Whether the app may write to shared storage outside its own folders.
pub fn storage_granted() -> bool {
    call("storageAccess", json!({}))
        .map(|answer| answer["granted"] == true)
        .unwrap_or(false)
}

/// Send the player to the "All files access" page for RomMArcade.  False when
/// there is no such page, as on a TV with Android 11 or 12.
pub fn ask_storage() -> bool {
    match call("askStorageAccess", json!({})) {
        Ok(answer) => answer["opened"] != false,
        Err(error) => {
            eprintln!("rommarcade: could not open All files access: {error}");
            false
        }
    }
}

/// Why a game cannot be kept or played yet, after `ask_storage` was asked.
/// `again` is what to press once access is on.
pub fn storage_help(opened: bool, again: &str) -> String {
    if opened {
        format!(
            "Turn on \"Allow access to manage all files\" for RomMArcade on the page that just \
             opened, then {again}. Games are kept in shared storage so emulators can open them."
        )
    } else {
        format!(
            "This TV has no setting for file access, so a computer has to allow it once: \
             {STORAGE_COMMAND}. Then {again}."
        )
    }
}

/// What a computer with adb runs for a TV that has no "All files access" page.
pub const STORAGE_COMMAND: &str =
    "adb shell appops set --uid com.rommarcade.app MANAGE_EXTERNAL_STORAGE allow";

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
    let relative = shared_relative(file, &shared_storage())?;
    Some(content_uri_for(&relative))
}

/// A document URI from RomMArcade's own read-only DocumentsProvider:
/// Flycast resolves game files through `DocumentsContract`, which does not
/// understand a FileProvider URI.  The provider exposes only the RomMArcade
/// folder and checks the launch's read grant before opening a file.
pub fn document_uri(file: &Path) -> Option<String> {
    let relative = shared_relative(file, &shared_storage())?;
    let relative = relative.to_string_lossy().replace('\\', "/");
    Some(format!(
        "content://com.rommarcade.app.documents/document/{}",
        encode(&relative)
    ))
}

/// The file's path below shared storage, resolving Android's two names for
/// the same folder: `EXTERNAL_STORAGE` is `/sdcard` (a symlink through
/// `/storage/self/primary`), while FileProvider's root is `/storage/emulated/0`.
/// A plain prefix check fails when the two are spelled differently.
fn shared_relative(file: &Path, root: &Path) -> Option<PathBuf> {
    let canonical_root = std::fs::canonicalize(root).unwrap_or_else(|_| root.to_path_buf());
    let canonical_file = std::fs::canonicalize(file).unwrap_or_else(|_| file.to_path_buf());
    if let Ok(relative) = canonical_file.strip_prefix(&canonical_root) {
        return Some(relative.to_path_buf());
    }
    let aliases = [
        root.to_path_buf(),
        PathBuf::from("/sdcard"),
        PathBuf::from("/storage/self/primary"),
        PathBuf::from("/storage/emulated/0"),
    ];
    aliases
        .iter()
        .find_map(|alias| file.strip_prefix(alias).ok().map(Path::to_path_buf))
}

fn content_uri_for(relative: &Path) -> String {
    let mut uri = String::from("content://com.rommarcade.app.fileprovider/my_images");
    for part in relative.components() {
        uri.push('/');
        uri.push_str(&encode(&part.as_os_str().to_string_lossy()));
    }
    uri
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

/// Whether and where Dolphin's save folder is mirrored, and whether Dolphin is
/// installed at all.
pub fn dolphin_status() -> Value {
    call("dolphinStatus", json!({}))
        .unwrap_or_else(|error| json!({"supported": false, "connected": false, "error": error}))
}

/// Opens Android's folder picker for Dolphin's DocumentsProvider and pulls its
/// saves into the mirror once the player picks the root.
pub fn connect_dolphin() -> Result<Value, String> {
    call("connectDolphin", json!({}))
}

/// Copies Dolphin's saves into the mirror that EmuLibrary scans.  A no-op when
/// the player has not connected Dolphin's folder.
pub fn pull_dolphin_saves() -> Result<Value, String> {
    call("dolphinPull", json!({}))
}

/// Copies saves RomMArcade wrote into the mirror back to Dolphin's folder, so
/// a restored save is what the game opens.
pub fn push_dolphin_saves() -> Result<Value, String> {
    call("dolphinPush", json!({}))
}

/// Dolphin's first-run answers, applied to its own `Config/Dolphin.ini`
/// through the connected DocumentsProvider tree.  On Android that folder is
/// private, so the desktop command-line switches and EmuLibrary config files
/// cannot reach it.  Without a connected tree this is a no-op.
pub fn prepare_dolphin_first_run() -> Result<Value, String> {
    let read = call("dolphinConfigRead", json!({}))?;
    if read["connected"] != true {
        return Ok(json!({"connected": false, "changed": false}));
    }
    let existing = read["text"].as_str().unwrap_or("");
    let merged = crate::domain::launching::merge_dolphin_first_run(existing);
    if merged == existing {
        return Ok(json!({"connected": true, "changed": false}));
    }
    let written = call("dolphinConfigWrite", json!({"text": merged}))?;
    if written["connected"] != true {
        return Ok(json!({"connected": false, "changed": false}));
    }
    Ok(json!({"connected": true, "changed": true}))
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_content_uri_resolves_the_sdcard_alias_android_uses() {
        let file = Path::new("/storage/emulated/0/RomMArcade/roms/ngc/Fire Emblem (USA).nkit.rvz");
        let relative = shared_relative(file, Path::new("/sdcard")).unwrap();
        assert_eq!(
            relative,
            Path::new("RomMArcade/roms/ngc/Fire Emblem (USA).nkit.rvz")
        );
        assert_eq!(
            content_uri_for(&relative),
            "content://com.rommarcade.app.fileprovider/my_images/RomMArcade/roms/ngc/Fire%20Emblem%20(USA).nkit.rvz"
        );
    }

    #[test]
    fn a_file_outside_shared_storage_has_no_content_uri() {
        let file = Path::new("/data/data/com.rommarcade.app/files/EmuLibrary/roms/ngc/a.rvz");
        assert_eq!(shared_relative(file, Path::new("/sdcard")), None);
    }
}
