//! Games and BIOS files from RomM onto this computer, and off it again.

use std::path::{Component, Path};
use std::sync::Arc;

use serde_json::{json, Value};

use super::accounts::saved_servers;
use super::core::{
    active_client, deeplink_take_payload, downloads_list_payload, emulation_bios_root,
    emulation_core, fetch_detail_rom, firmware_list, focus_main_window, int_of, or_empty,
    CommandError, CoreState,
};
use super::emulation::away;
use super::platforms::platforms;
use crate::domain::config::truthy;
use crate::domain::naming::InstallError;
use crate::domain::romm::RomMClient;

fn refused(error: InstallError) -> CommandError {
    let mut out = CommandError::new(409, error.message);
    if let Value::Object(payload) = error.payload {
        out.extra.extend(payload);
    }
    out
}

/// The first platform row one of these keys names.
pub(crate) fn platform_of(
    core: &CoreState,
    keys: &[String],
) -> Result<Option<Value>, CommandError> {
    let rows = platforms(core)?;
    let named = |row: &Value, key: &str| {
        ["id", "fs_slug", "slug"]
            .iter()
            .any(|field| or_empty(row.get(*field)).eq_ignore_ascii_case(key))
    };
    Ok(keys
        .iter()
        .filter(|key| !key.is_empty())
        .find_map(|key| rows.iter().find(|row| named(row, key)).cloned()))
}

/// `POST /api/install`.
pub fn install_from(core: &CoreState, body: &Value) -> Result<Value, CommandError> {
    emulation_core(&core.native, core.status.config())?;
    let rom_id = int_of(body.get("rom_id"));
    if rom_id <= 0 {
        return Err(CommandError::new(400, "A rom_id is required."));
    }
    let client = active_client(core.status.config())?;
    let rom = fetch_detail_rom(core, &client, rom_id)?;
    install_rom(core, client, &rom)
}

/// Put a game RomM described in the download queue.
pub(super) fn install_rom(
    core: &CoreState,
    client: RomMClient,
    rom: &Value,
) -> Result<Value, CommandError> {
    let keys = ["platform_fs_slug", "platform_slug", "platform_id"];
    let platform = platform_of(core, &keys.map(|key| or_empty(rom.get(key))))?;
    let mapping = platform.map_or(Value::Null, |mut row| row["local"].take());
    if or_empty(mapping.get("path")).is_empty() {
        let name = or_empty(rom.get("platform_name"));
        let name = if name.is_empty() {
            "this platform".to_string()
        } else {
            name
        };
        let message = format!(
            "No game folder is set for {name}. \
             Choose where games should be stored in Settings, Emulators."
        );
        return Err(CommandError::new(409, message));
    }
    let job = core.downloads.add_rom(rom, &mapping, client);
    Ok(json!({"download": job.map_err(refused)?}))
}

/// `POST /api/bios`: a platform's BIOS files, or the one named.
pub fn fetch_bios_from(core: &CoreState, body: &Value) -> Result<Value, CommandError> {
    emulation_core(&core.native, core.status.config())?;
    let platform_id = int_of(body.get("platform_id"));
    if platform_id <= 0 {
        return Err(CommandError::new(400, "A platform_id is required."));
    }
    let platform = platform_of(core, &[platform_id.to_string()])?
        .ok_or_else(|| CommandError::new(404, "No such platform in this RomM library."))?;
    let client = active_client(core.status.config())?;
    let mut firmware = firmware_list(core, &client, platform_id)?;
    let wanted = int_of(body.get("firmware_id"));
    if wanted != 0 {
        firmware.retain(|item| int_of(item.get("id")) == wanted);
        if firmware.is_empty() {
            let message = "No such BIOS file in RomM for this platform.";
            return Err(CommandError::new(404, message));
        }
    }
    let root = emulation_bios_root(&core.native);
    let set = or_empty(body.get("bios_set"));
    if !set.is_empty() {
        let pattern = bios_set_pattern(core, &platform, &set)?;
        firmware.retain(|item| glob(&pattern, &or_empty(item.get("file_name"))));
        if firmware.is_empty() {
            let message = format!("RomM has no {set} for this platform. Upload its files there.");
            return Err(CommandError::new(404, message));
        }
        let job = core
            .downloads
            .add_bios_set(&platform, &set, &firmware, &root, &client)
            .map_err(refused)?;
        return Ok(json!({
            "platform": platform["fs_slug"],
            "total": firmware.len(),
            "downloads": job.into_iter().collect::<Vec<_>>(),
        }));
    }
    let jobs = core
        .downloads
        .add_bios(&platform, &firmware, &root, &client);
    let jobs = jobs.map_err(refused)?;
    Ok(json!({
        "platform": platform["fs_slug"],
        "total": firmware.len(),
        "skipped": firmware.len() - jobs.len(),
        "downloads": jobs,
    }))
}

/// The file names of firmware that is many files, as the catalogue has them.
fn bios_set_pattern(core: &CoreState, platform: &Value, set: &str) -> Result<String, CommandError> {
    let rows = platform["local"]["bios_status"].as_array();
    rows.into_iter()
        .flatten()
        .find(|row| row["name"] == set)
        .map(|row| or_empty(row.get("pattern")))
        .filter(|pattern| !pattern.is_empty())
        .ok_or_else(|| {
            core.downloads
                .log(&format!("no BIOS set named {set:?} for this platform"));
            CommandError::new(404, format!("{set} is not something this platform needs."))
        })
}

/// Shell-style `*`, whatever the case.
fn glob(pattern: &str, name: &str) -> bool {
    let (pattern, name) = (pattern.to_lowercase(), name.to_lowercase());
    let mut parts = pattern.split('*');
    let Some(mut rest) = name.strip_prefix(parts.next().unwrap_or("")) else {
        return false;
    };
    let mut parts: Vec<&str> = parts.collect();
    let Some(last) = parts.pop() else {
        return rest.is_empty();
    };
    for part in parts {
        let Some(at) = rest.find(part) else {
            return false;
        };
        rest = &rest[at + part.len()..];
    }
    rest.ends_with(last)
}

/// Whether a path is below a folder, by name and by where links lead.
fn is_below(path: &Path, folder: &Path) -> bool {
    let plain = |path: &Path| !path.components().any(|part| part == Component::ParentDir);
    if !plain(path) || !path.starts_with(folder) || path == folder {
        return false;
    }
    // The entry itself may be a link; the folder it is in must be ours.
    let parent = path.parent().and_then(|parent| parent.canonicalize().ok());
    match (parent, folder.canonicalize()) {
        (Some(parent), Ok(folder)) => parent.starts_with(folder),
        _ => false,
    }
}

/// `POST /api/installs/{rom}/uninstall`.  Saves are not touched.
pub fn uninstall_from(core: &CoreState, rom_id: i64) -> Result<Value, CommandError> {
    let entry = core
        .state
        .install_for(rom_id)
        .ok_or_else(|| CommandError::new(404, "That game is not installed on this machine."))?;
    if core.downloads.installing(rom_id) {
        return Err(CommandError::new(409, "That game is still installing."));
    }
    let keys = ["platform", "platform_slug"].map(|key| or_empty(entry.get(key)));
    let platform = platform_of(core, &keys)?.unwrap_or(Value::Null);
    let folder = or_empty(platform["local"].get("path"));
    let path = or_empty(entry.get("path"));
    let target = Path::new(&path);
    if folder.is_empty() || !is_below(target, Path::new(&folder)) {
        return Err(CommandError::new(
            400,
            "Refusing to remove a path outside this machine's game folders.",
        ));
    }
    let removed = if target.is_dir() && !target.is_symlink() {
        std::fs::remove_dir_all(target)
    } else {
        std::fs::remove_file(target)
    };
    removed.map_err(|error| {
        CommandError::new(500, format!("The game could not be removed: {error}"))
    })?;
    // The copies an emulator was given in its own folder go with the game.
    #[cfg(target_os = "android")]
    crate::domain::readable::forget_copies(&crate::android::shared_storage(), target);
    core.state.forget(rom_id);
    let log = format!("uninstalled rom {rom_id} -> {path} (saves removed: 0)");
    core.downloads.log(&log);
    Ok(json!({"removed": true, "rom_id": rom_id, "path": path, "saves_removed": 0, "saves": []}))
}

/// Ask again for what an earlier run left unfinished.  A game or file that is
/// gone is dropped; while RomM cannot be reached it waits for the next run.
pub fn resume(core: &CoreState) {
    let servers = saved_servers(core.status.config());
    for entry in core.downloads.left() {
        let server = or_empty(entry.get("server"));
        if !server.is_empty() && server != servers.active.0 {
            // Its numbers mean other games on this server.  It waits for its
            // own, unless that one is gone.
            if !servers.ids.contains(&server) {
                core.downloads.settle_left(&or_empty(entry.get("id")));
            }
            continue;
        }
        let name = or_empty(entry.get("name"));
        let asked = if entry["kind"] == "rom" {
            install_from(core, &entry).map(|mut answer| answer["download"].take())
        } else {
            fetch_bios_from(core, &entry).map(|mut answer| answer["downloads"][0].take())
        };
        match asked {
            Ok(job) => {
                let id = or_empty(job.get("id"));
                core.downloads.mark_resumed(&id);
                let request = or_empty(entry.get("sent"));
                if !request.is_empty() {
                    core.downloads.mark_sent(&id, &request);
                }
                let note = format!("resumed {name:?} after a restart");
                core.downloads.log(&note);
            }
            Err(error) => {
                let note = format!("could not resume {name:?}: {}", error.error);
                core.downloads.log(&note);
                if error.romm_status == Some(0) {
                    continue;
                }
            }
        }
        core.downloads.settle_left(&or_empty(entry.get("id")));
    }
}

/// `GET /api/pulse`: everything the page watches between actions.
pub fn pulse_from(core: &CoreState) -> Value {
    let mut out = downloads_list_payload(core);
    out["deeplink"] = deeplink_take_payload(core)["target"].take();
    out
}

#[tauri::command]
pub async fn core_install(
    core: tauri::State<'_, Arc<CoreState>>,
    body: Value,
) -> Result<Value, CommandError> {
    // A phone downloads into shared storage, which needs All files access.
    #[cfg(target_os = "android")]
    if !crate::android::storage_granted() {
        let opened = crate::android::ask_storage();
        let mut error =
            CommandError::new(409, crate::android::storage_help(opened, "install again"));
        error
            .extra
            .insert("needs_storage_access".into(), serde_json::json!(true));
        return Err(error);
    }
    away(core, move |core| install_from(core, &body)).await
}

#[tauri::command]
pub async fn core_bios_fetch(
    core: tauri::State<'_, Arc<CoreState>>,
    body: Value,
) -> Result<Value, CommandError> {
    away(core, move |core| fetch_bios_from(core, &body)).await
}

#[tauri::command]
pub async fn core_uninstall(
    core: tauri::State<'_, Arc<CoreState>>,
    rom: i64,
) -> Result<Value, CommandError> {
    away(core, move |core| uninstall_from(core, rom)).await
}

#[tauri::command]
pub fn core_pulse(
    core: tauri::State<'_, Arc<CoreState>>,
    link: tauri::State<'_, Arc<crate::link::LinkService>>,
    app: tauri::AppHandle,
) -> Value {
    let mut out = pulse_from(&core);
    out["phones"] = serde_json::json!(link.phones.take_notices());
    out["requests"] = serde_json::json!(core.requests.take_notices());
    if truthy(&out["deeplink"]) {
        focus_main_window(&app);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::commands::core::tests::temp_dir;

    #[test]
    fn a_set_is_its_pattern_whatever_the_case() {
        assert!(glob("*.nca", "0A1b.CNMT.nca") && glob("*.NCA", "a.nca"));
        assert!(!glob("*.nca", "prod.keys") && !glob("*.nca", "a.nca.part"));
        assert!(
            glob("a*b*c", "aXbYc") && !glob("a*b*c", "acb") && glob("a", "A") && !glob("a", "ab")
        );
    }

    #[test]
    fn an_install_left_by_another_server_waits_for_it() {
        use crate::commands::core::tests::{core_for, stub_log};
        use crate::domain::downloads::DownloadManager;
        let dir = temp_dir("resume-servers");
        let (url, asked) = stub_log(vec![]);
        let mut core = core_for(&dir, &url);
        let config = core.status.config();
        config
            .add_server("http://two", None, "", false, Some("srv2"))
            .unwrap();
        let file = dir.join("transfers.json");
        let left = |id: &str, server: &str| json!({"id": id, "kind": "rom", "rom_id": 7, "name": "Game", "server": server});
        let rows = json!([left("j-1", "srv2"), left("j-2", "gone")]);
        std::fs::write(&file, rows.to_string()).unwrap();
        core.downloads = DownloadManager::new(core.state.clone(), None, Some(file), 1);
        resume(&core);
        let left = core.downloads.left();
        assert_eq!(left.len(), 1);
        assert_eq!(left[0]["id"], "j-1");
        assert!(core.downloads.list().is_empty() && asked.lock().unwrap().is_empty());
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn only_what_is_inside_the_game_folder_may_go() {
        let root = temp_dir("uninstall");
        std::fs::create_dir_all(root.join("nes/sub")).unwrap();
        std::fs::create_dir_all(root.join("nes-other")).unwrap();
        let nes = root.join("nes");
        assert!(is_below(&nes.join("a.nes"), &nes));
        assert!(is_below(&nes.join("sub/a.nes"), &nes));
        assert!(!is_below(&nes, &nes));
        assert!(!is_below(&root.join("nes-other/a"), &nes));
        assert!(!is_below(&nes.join("../nes-other/a"), &nes));
        #[cfg(unix)]
        {
            std::os::unix::fs::symlink(root.join("nes-other"), nes.join("link")).unwrap();
            assert!(!is_below(&nes.join("link/a"), &nes));
            assert!(is_below(&nes.join("link"), &nes));
        }
    }
}
