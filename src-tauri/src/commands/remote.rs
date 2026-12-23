//! What a linked phone may run on this machine beyond its games list.
//!
//! With a machine picked in the phone's header, the phone's page sends that
//! machine the commands it would have run itself.  `run` is the whole list:
//! what acts on this machine's games, saves, emulators and BIOS files.
//! Settings, sign-ins and the PIN lock are not on it, and neither is a
//! RetroAchievements password: requests are signed but not hidden.
//!
//! Games and platforms are named by RomM's ids, which mean something else on
//! another server.  The phone sends the names with them, and `same_library`
//! refuses when they do not match here.

use std::sync::Arc;

use serde_json::{json, Value};

use super::core::{
    active_client, emulation_bios_from, emulation_configs_from, emulation_emulators_from,
    emulation_input_from, emulation_launch_plan_from, emulation_layout_from,
    emulation_prepare_input_from, emulation_saves_from, emulation_status_from, game_history_from,
    installs_payload, installs_repair_payload, int_of, or_empty, rom_playtime_payload,
    rom_playtime_reset_payload, CommandError, CoreState,
};
use super::{bios, emulation, installs, platforms, play, saves, shelf, states, tools};
use crate::domain::config::truthy;

type Answer = Result<Value, CommandError>;

/// The game a command is about, or 0.
fn rom_of(args: &Value) -> i64 {
    match int_of(args.get("rom")) {
        0 => int_of(args["body"].get("rom_id")),
        rom => rom,
    }
}

/// RomM's id of the platform a command is about, or 0.  Emulator commands name
/// theirs by slug, which every server shares.
fn platform_of(args: &Value) -> i64 {
    match args["platform"].as_i64() {
        Some(platform) => platform,
        None => int_of(args["body"].get("platform_id")),
    }
}

/// The game's file name in this device's library.
pub fn rom_name(core: &CoreState, rom: i64) -> Result<String, CommandError> {
    let library = shelf::library(core)?;
    let row = library
        .items
        .iter()
        .find(|row| int_of(row.get("id")) == rom);
    if let Some(name) = row.and_then(|row| row["fs_name"].as_str()) {
        return Ok(name.to_string());
    }
    // Another version of a game may not be on the shelf.
    let rom = active_client(core.status.config())?
        .rom(rom)
        .map_err(CommandError::from_romm)?;
    Ok(or_empty(rom.get("fs_name")))
}

fn platform_name(core: &CoreState, platform: i64) -> Result<String, CommandError> {
    let row = installs::platform_of(core, &[platform.to_string()])?;
    Ok(row.map_or(String::new(), |row| or_empty(row.get("fs_slug"))))
}

/// The phone's half: name what the ids in the arguments mean to it.
pub fn names(core: &CoreState, args: &Value) -> Answer {
    let mut out = json!({});
    let (rom, platform) = (rom_of(args), platform_of(args));
    if rom > 0 {
        out["fs_name"] = json!(rom_name(core, rom)?);
    }
    if platform > 0 {
        out["platform"] = json!(platform_name(core, platform)?);
    }
    Ok(out)
}

fn another_library() -> CommandError {
    CommandError::new(
        409,
        "This machine uses a different RomM server than the phone, so it can't tell which game you mean. Use the same server on both.",
    )
}

/// The machine's half: refuse a game whose file name differs here.
pub fn same_rom(core: &CoreState, rom: i64, expected: &str) -> Result<(), CommandError> {
    let same = match rom_name(core, rom) {
        Ok(name) => !expected.is_empty() && name == expected,
        Err(error) if error.romm_status == Some(404) || error.status == 404 => false,
        Err(error) => return Err(error),
    };
    same.then_some(()).ok_or_else(another_library)
}

fn same_library(core: &CoreState, args: &Value, names: &Value) -> Result<(), CommandError> {
    let (rom, platform) = (rom_of(args), platform_of(args));
    if rom > 0 {
        same_rom(core, rom, names["fs_name"].as_str().unwrap_or(""))?;
    }
    if platform > 0 {
        let expected = names["platform"].as_str().unwrap_or("");
        if expected.is_empty() || platform_name(core, platform)? != expected {
            return Err(another_library());
        }
    }
    Ok(())
}

/// Run one command of the page here, for a phone.
pub fn run(core: &Arc<CoreState>, command: &str, args: &Value, names: &Value) -> Answer {
    same_library(core, args, names)?;
    let rom = rom_of(args);
    let platform = platform_of(args);
    let body = &args["body"];
    let text = |key: &str| args[key].as_str().unwrap_or("");
    let on = |key: &str| args.get(key).is_some_and(truthy);
    let (native, config) = (&core.native, core.status.config());
    match command {
        // Games.
        "core_rom" => Ok(json!({"rom": platforms::rom_from(core, rom)?})),
        "core_platforms_all" => platforms::platforms_from(core, true),
        "core_installs" => installs_payload(core),
        "core_installs_repair" => installs_repair_payload(core),
        "core_history" => game_history_from(core),
        "core_play" => play::play_from(core, body),
        "core_play_stop" => Ok(core.play.stop("requested")),
        "core_game_session" => Ok(core.play.session()),
        "core_rom_playtime" => Ok(rom_playtime_payload(core, rom)),
        "core_rom_playtime_reset" => Ok(rom_playtime_reset_payload(core, rom)),
        "core_rom_troubleshoot" => tools::troubleshoot_from(core, rom),
        "core_rom_highscores" => tools::highscores_from(core, rom),
        "core_rom_patch" => tools::patch_from(core, rom, body),
        // Saves and states.
        "core_rom_saves" => saves::saves_from(core, rom),
        "core_save_channels" => {
            let query: shelf::Query =
                serde_json::from_value(args["query"].clone()).unwrap_or_default();
            let [channel, cursor] =
                ["channel", "cursor"].map(|key| shelf::first(&query, key).trim());
            saves::channels_from(core, rom, channel, cursor)
        }
        "core_save_bind" => saves::bind_from(core, rom, body),
        "core_save_snapshot" => saves::snapshot_from(core, rom, body),
        "core_save_restore" => saves::restore_from(core, rom, int_of(body.get("save_id"))),
        "core_save_upload" => saves::upload_from(core, rom, &or_empty(body.get("name"))),
        "core_save_slot" => saves::set_slot_from(core, rom, &or_empty(body.get("slot"))),
        "core_save_slot_create" => {
            let seed = body.get("seed").is_none_or(truthy);
            saves::create_slot_from(core, rom, &or_empty(body.get("slot")), seed)
        }
        "core_rom_states" => states::states_from(core, rom),
        "core_state_download" => states::download_from(core, rom, int_of(args.get("state"))),
        "core_state_play" => play::play_state_from(core, rom, int_of(args.get("state"))),
        "core_state_upload" => states::upload_from(core, rom, &or_empty(body.get("name"))),
        "core_states_clear" => states::clear_from(core, rom),
        // Emulators.
        "core_emulation_status" => Ok(emulation_status_from(native, config)),
        "core_emulation_layout" => emulation_layout_from(native, config),
        "core_emulation_emulators" => emulation_emulators_from(native, config, text("platform")),
        "core_emulation_platform" => emulation::platform_from(core, text("platform")),
        "core_emulation_choose_emulator" => {
            emulation::choose_emulator_from(core, text("platform"), body)
        }
        "core_emulation_launch_plan" => emulation_launch_plan_from(native, config, &args["args"]),
        "core_emulation_configs" => emulation_configs_from(native, config, &args["args"]),
        "core_emulation_config" => emulation::config_from(core, text("slug")),
        "core_emulation_input" => emulation_input_from(core, text("platform")),
        "core_emulation_prepare_input" => emulation_prepare_input_from(core, body),
        "core_emulation_bios" => {
            emulation_bios_from(native, config, text("platform"), text("emulator"))
        }
        "core_emulation_saves" => emulation_saves_from(
            native,
            config,
            text("platform"),
            text("emulator"),
            on("checksum"),
            on("include_missing"),
        ),
        "core_emulation_cores" => emulation::cores_from(core, text("platform"), text("emulator")),
        "core_emulation_core_install" => emulation::install_core_from(core, body),
        "core_emulation_core_uninstall" => emulation::uninstall_core_from(core, body),
        "core_emulation_install" => emulation::install_from(core, body),
        "core_emulation_uninstall" => emulation::uninstall_from(core, body),
        "core_emulation_jobs" => emulation::jobs_from(core, int_of(args.get("limit"))),
        "core_emulation_job" => emulation::job_from(core, text("id")),
        "core_emulation_updates" => Ok(emulation::updates_from(core, on("force"))),
        "core_emulation_updates_check" => Ok(emulation::updates_from(core, true)),
        "core_emulation_update" => emulation::update_from(core, body),
        "core_emulation_cheevos" => emulation::cheevos_from(core),
        "core_emulation_cheevos_login" if !truthy(&body["password"]) => {
            emulation::cheevos_login_from(core, body)
        }
        "core_emulation_cheevos_logout" => emulation::cheevos_logout_from(core, body),
        // BIOS files.
        "core_bios_fetch" => installs::fetch_bios_from(core, body),
        "core_bios_local" => bios::local_from(core, platform),
        "core_bios_local_upload" => bios::upload_from(core, body),
        "core_bios_local_delete" => bios::delete_from(core, body),
        "core_bios_repair" => bios::repair_from(core, body),
        _ => Err(CommandError::new(
            400,
            "A phone can't do that on this machine. Do it on the machine itself.",
        )),
    }
}
