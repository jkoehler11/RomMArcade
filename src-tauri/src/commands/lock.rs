//! The `/api/kiosk/*` commands, and the operator gate in front of every command.
//!
//! The Python service asks for the operator before any mutating route.  A
//! ported route never reaches that check, so `gate` asks the same question
//! for every invoke, before the command runs.

use std::sync::Arc;

use serde_json::Value;

use crate::commands::core::{CommandError, CoreState};
use crate::domain::lock::LockError;

/// Commands a locked cabinet may run: the reads, plus the writes the Python
/// gate lets through (`KIOSK_ALLOWED_WRITES` and the lock's own routes).
///
/// Anything not named here is treated as a write, so a new command is locked
/// until somebody decides otherwise.
const OPEN_COMMANDS: &[&str] = &[
    // The shell's own state and recovery, not API routes.
    "app_status",
    "backend_retry",
    // Allowed writes.
    "core_play",
    "core_play_stop",
    "core_deeplink_push",
    "core_window_fullscreen",
    "core_android_ask_storage",
    "core_android_storage",
    "core_android_leave",
    "core_android_keyboard",
    "core_android_open_url",
    "core_android_open_app",
    // Only reads and connects the emulator's own folder; it changes no config.
    "core_dolphin_status",
    "core_dolphin_connect",
    "core_play_returned",
    "core_lock_disable",
    "core_lock_relock",
    // Reading or closing the phone-link screen changes nothing.
    "core_link_status",
    "core_link_close",
    "core_phones",
    // The phone's own list of arcades and the machine it shows.
    "core_arcades",
    "core_arcade_select",
    "core_arcade_pending",
    "core_lock_unlock",
    // Reads.
    "core_server_permissions",
    "core_requests",
    "core_screenscraper",
    "core_achievements",
    "core_collection_get",
    "core_collection_roms",
    "core_collections",
    "core_config_get",
    "core_controllers",
    "core_debug",
    "core_deeplink_get",
    "core_displays",
    "core_downloads_list",
    "core_emulation_bios",
    "core_emulation_cheevos",
    "core_emulation_config",
    "core_emulation_configs",
    "core_emulation_cores",
    "core_emulation_emulators",
    "core_emulation_input",
    "core_emulation_job",
    "core_emulation_jobs",
    "core_emulation_launch_plan",
    "core_emulation_layout",
    "core_emulation_platform",
    "core_emulation_saves",
    "core_emulation_status",
    "core_emulation_updates",
    "core_favorites",
    "core_firmware",
    "core_genre_shelves",
    "core_genres",
    "core_highscores_status",
    "core_history",
    "core_installs",
    "core_library",
    "core_library_progress",
    "core_lock_status",
    "core_log_tail",
    "core_music_facets",
    "core_music_favorites",
    "core_music_games",
    "core_music_home",
    "core_music_playlist_tracks",
    "core_music_playlists",
    "core_music_tracks",
    "core_platforms",
    "core_play_next",
    "core_player_command",
    "core_player_get",
    // Sent every second while a track plays: as a write it would keep an
    // unlocked session open for as long as the music lasts.
    "core_player_update",
    "core_rom",
    "core_rom_achievements",
    "core_rom_by_igdb",
    "core_rom_media",
    "core_rom_notes",
    "core_rom_playtime",
    "core_rom_similar",
    "core_rom_soundtracks",
    "core_roms",
    "core_servers_list",
    "core_supported_platforms",
    "core_task",
    "core_update_get",
    "core_virtual_collection_roms",
    "core_virtual_collections",
    "core_upload_check",
    "core_bios_local",
    "core_search",
    "core_rom_saves",
    "core_rom_troubleshoot",
    "core_rom_highscores",
    "core_save_channels",
    "core_rom_states",
    "core_game_session",
    "core_status",
    "core_pulse",
];

/// Writes the page makes by itself, as when the next track starts: they need
/// the operator, but must not keep an unlocked session open.
const QUIET_COMMANDS: &[&str] = &["core_page_settings_save"];

impl From<LockError> for CommandError {
    fn from(error: LockError) -> Self {
        let mut out = CommandError::new(error.status, error.message);
        out.extra = error.extra;
        out
    }
}

/// Refuse a mutating command while Big Picture is locked.
pub fn gate(core: &CoreState, command: &str) -> Result<(), CommandError> {
    let config = core.status.config();
    let allowed = OPEN_COMMANDS.contains(&command)
        || if QUIET_COMMANDS.contains(&command) {
            core.operator.quiet_writes_allowed(config)
        } else {
            core.operator.writes_allowed(config)
        };
    if allowed {
        return Ok(());
    }
    Err(LockError::locked().into())
}

fn field(body: &Option<Value>, key: &str) -> Value {
    body.as_ref()
        .and_then(|body| body.get(key))
        .cloned()
        .unwrap_or(Value::Null)
}

/// Run a PIN check off the UI thread: scrypt is slow on purpose.
async fn blocking(
    core: &Arc<CoreState>,
    work: impl FnOnce(&CoreState) -> Result<Value, LockError> + Send + 'static,
) -> Result<Value, CommandError> {
    let core = core.clone();
    tauri::async_runtime::spawn_blocking(move || work(&core))
        .await
        .map_err(|error| CommandError::new(500, error.to_string()))?
        .map_err(CommandError::from)
}

#[tauri::command]
pub fn core_lock_status(core: tauri::State<'_, Arc<CoreState>>) -> Value {
    core.operator.status(core.status.config())
}

#[tauri::command]
pub fn core_lock_relock(core: tauri::State<'_, Arc<CoreState>>) -> Value {
    core.operator.relock(core.status.config())
}

#[tauri::command]
pub async fn core_lock_unlock(
    core: tauri::State<'_, Arc<CoreState>>,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    let pin = field(&body, "pin");
    blocking(&core, move |core| {
        core.operator.unlock(core.status.config(), &pin)
    })
    .await
}

#[tauri::command]
pub async fn core_lock_enable(
    core: tauri::State<'_, Arc<CoreState>>,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    let pin = field(&body, "pin");
    blocking(&core, move |core| {
        core.operator.enable(core.status.config(), &pin)
    })
    .await
}

#[tauri::command]
pub async fn core_lock_disable(
    core: tauri::State<'_, Arc<CoreState>>,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    let pin = field(&body, "pin");
    blocking(&core, move |core| {
        core.operator.disable(core.status.config(), &pin)
    })
    .await
}

#[tauri::command]
pub async fn core_lock_set_pin(
    core: tauri::State<'_, Arc<CoreState>>,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    let current = field(&body, "current");
    let pin = field(&body, "pin");
    blocking(&core, move |core| {
        core.operator.set_pin(core.status.config(), &current, &pin)
    })
    .await
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use std::collections::BTreeSet;

    /// Every command name between `generate_handler![` and its closing bracket.
    fn registered() -> BTreeSet<String> {
        let source = include_str!("../lib.rs");
        let list = source
            .split_once("generate_handler![")
            .and_then(|(_, rest)| rest.split_once(']'))
            .map(|(list, _)| list)
            .expect("lib.rs registers its commands");
        list.split(',')
            .filter_map(|path| path.trim().rsplit("::").next())
            .filter(|name| !name.is_empty())
            .map(str::to_string)
            .collect()
    }

    #[test]
    fn every_open_command_exists() {
        let registered = registered();
        assert!(registered.len() > 80, "the parser still reads lib.rs");
        for name in OPEN_COMMANDS {
            assert!(registered.contains(*name), "{name} is not registered");
        }
    }

    #[test]
    fn the_page_may_call_every_registered_command() {
        let permissions = include_str!("../../permissions/app.toml");
        for name in registered() {
            assert!(
                permissions.contains(&format!("\"{name}\"")),
                "{name} is missing from permissions/app.toml"
            );
        }
    }

    /// The locked set, spelled out: moving a command into `OPEN_COMMANDS`
    /// must also remove it here.
    #[test]
    fn the_mutating_commands_stay_behind_the_pin() {
        let locked: BTreeSet<String> = registered()
            .into_iter()
            .filter(|name| !OPEN_COMMANDS.contains(&name.as_str()))
            .collect();
        let expected: BTreeSet<String> = [
            "core_collection_create",
            "core_collection_delete",
            "core_collection_roms_add",
            "core_collection_roms_remove",
            "core_collection_update",
            "core_config_test",
            "core_downloads_cancel",
            "core_downloads_clear",
            "core_emulation_cheevos_login",
            "core_emulation_cheevos_logout",
            "core_emulation_choose_emulator",
            "core_emulation_core_install",
            "core_emulation_core_uninstall",
            "core_emulation_install",
            "core_emulation_layout_set",
            "core_emulation_prepare_input",
            "core_emulation_uninstall",
            "core_emulation_update",
            "core_emulation_updates_check",
            "core_firmware_delete",
            "core_firmware_upload",
            "core_bios_local_delete",
            "core_bios_local_upload",
            "core_bios_repair",
            "core_config_save",
            "core_bios_fetch",
            "core_install",
            "core_theme_install",
            "core_theme_remove",
            "core_page_settings_save",
            "core_uninstall",
            "core_account_add",
            "core_account_remove",
            "core_account_use",
            "core_assets_delete",
            "core_save_bind",
            "core_rom_patch",
            "core_save_change",
            "core_save_restore",
            "core_save_slot",
            "core_save_slot_create",
            "core_save_snapshot",
            "core_save_upload",
            "core_state_download",
            "core_state_play",
            "core_state_upload",
            "core_states_clear",
            "core_installs_repair",
            "core_library_save",
            "core_lock_enable",
            "core_lock_set_pin",
            "core_music_favorite",
            "core_link_open",
            "core_arcade_send",
            "core_arcade_approve",
            "core_arcade_deny",
            "core_arcade_forget",
            "core_arcade_link",
            "core_arcade_manage",
            "core_phone_forget",
            "core_pair_poll",
            "core_pair_start",
            "core_platform_add",
            "core_platforms_all",
            "core_rom_doc_delete",
            "core_rom_doc_upload",
            "core_rom_file_delete",
            "core_rom_gamefaqs",
            "core_rom_manual_delete",
            "core_rom_manual_redownload",
            "core_rom_note_delete",
            "core_rom_note_save",
            "core_rom_playtime_reset",
            "core_rom_rescan",
            "core_rom_screenshot_delete",
            "core_rom_screenshot_upload",
            "core_rom_soundtrack_delete",
            "core_rom_soundtrack_upload",
            "core_rom_soundtracks_retag",
            "core_servers_activate",
            "core_servers_add",
            "core_servers_remove",
            "core_set_favorite",
            "core_set_play_next",
            "core_soundtrack_inspect",
            "core_update_check",
            "core_update_dismiss",
            "core_update_install",
            "core_library_refresh",
            "core_library_read",
            "core_window_action",
        ]
        .into_iter()
        .map(str::to_string)
        .collect();
        assert_eq!(locked, expected);
    }

    /// A lock command added without an entry in the fixture fails here (#303).
    #[test]
    fn every_lock_command_has_its_answers_in_the_fixture() {
        let fixture: Value =
            serde_json::from_str(include_str!("../../tests/fixtures/lock_routes.json")).unwrap();
        let has = |path: &str, refusal: bool| {
            fixture.as_object().unwrap().values().any(|row| {
                row["path"] == path && (row["status"].as_u64().unwrap() >= 400) == refusal
            })
        };
        let missing = |commands: &BTreeSet<String>| -> Vec<String> {
            let names = commands
                .iter()
                .filter_map(|name| name.strip_prefix("core_lock_"));
            names
                .filter(|name| {
                    // The route of each, as `transport.ts` maps them.
                    let path = match *name {
                        "status" => "/api/kiosk".to_string(),
                        "relock" => "/api/kiosk/lock".to_string(),
                        "set_pin" => "/api/kiosk/pin".to_string(),
                        name => format!("/api/kiosk/{name}"),
                    };
                    let refuses = !["status", "relock"].contains(name);
                    !has(&path, false) || (refuses && !has(&path, true))
                })
                .map(str::to_string)
                .collect()
        };
        let mut commands = registered();
        assert!(commands.contains("core_lock_unlock"));
        assert_eq!(missing(&commands), Vec::<String>::new());
        commands.insert("core_lock_extend".to_string());
        assert_eq!(missing(&commands), ["extend"]);
    }

    #[test]
    fn a_refusal_carries_the_fields_the_page_reads() {
        let error = serde_json::to_value(CommandError::from(LockError::locked())).unwrap();
        assert_eq!(error["status"], json!(403));
        assert_eq!(error["kiosk"], json!(true));
        assert!(error["error"].as_str().unwrap().contains("Enter the PIN"));
    }
}
