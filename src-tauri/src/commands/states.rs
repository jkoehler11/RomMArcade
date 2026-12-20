//! Save states: what RomM holds for a game, and copying one here or there.
//!
//! A state belongs to the emulator, core and version that wrote it, so none is
//! ever copied without being asked for.

use std::path::{Path, PathBuf};
use std::sync::Arc;

use serde_json::{json, Value};

use super::core::{emulation_core, int_of, or_empty, CommandError, CoreState};
use super::emulation::away;
use super::saves::{labels, read_all, romm_said, Game};
use crate::domain::config::truthy;
use crate::domain::library::splitext;
use crate::domain::saves::{
    back_up, backup_name, iso, matches_stem, parse_iso, rom_stem, set_time, write_atomic,
    MAX_UPLOAD,
};

/// RetroArch keeps one folder per core; a deeper tree is something else.
const DEPTH: usize = 3;
const PICTURES: [&str; 4] = [".png", ".jpg", ".jpeg", ".webp"];
const NO_FOLDER: &str = "No save-state folder is known for this platform.";

fn refused(message: impl Into<String>) -> CommandError {
    CommandError::new(409, message)
}

struct LocalState {
    name: String,
    path: PathBuf,
    size: u64,
    modified: String,
}

/// The state files of one game below its emulator's state folder.
fn local_states(root: &Path, stem: &str) -> Vec<LocalState> {
    fn walk(folder: &Path, depth: usize, stem: &str, out: &mut Vec<LocalState>) {
        let entries = std::fs::read_dir(folder).into_iter().flatten().flatten();
        let mut entries: Vec<_> = entries
            .map(|entry| (entry.file_name().to_string_lossy().into_owned(), entry))
            // Hidden: our own backups, never a state the emulator wrote.
            .filter(|(name, _)| !name.starts_with('.'))
            .collect();
        entries.sort_by(|a, b| a.0.cmp(&b.0));
        let mut folders = Vec::new();
        for (name, entry) in entries {
            if entry.file_type().is_ok_and(|kind| kind.is_dir()) {
                folders.push(entry.path());
                continue;
            }
            let lowered = name.to_lowercase();
            let passing = [".part", ".tmp", "~", ".entry"];
            let picture = PICTURES.contains(&splitext(&lowered).1.as_str());
            if picture
                || passing.iter().any(|end| lowered.ends_with(end))
                || !matches_stem(&name, stem)
            {
                continue;
            }
            let Ok(meta) = entry
                .path()
                .metadata()
                .map(|meta| (meta.len(), meta.modified()))
            else {
                continue;
            };
            let modified = meta.1.ok();
            let modified = modified.and_then(|at| at.duration_since(std::time::UNIX_EPOCH).ok());
            out.push(LocalState {
                name,
                path: entry.path(),
                size: meta.0,
                modified: modified.map_or(String::new(), |since| iso(since.as_secs_f64())),
            });
        }
        if depth + 1 < DEPTH {
            for folder in folders {
                walk(&folder, depth + 1, stem, out);
            }
        }
    }
    let mut out = Vec::new();
    if !root.as_os_str().is_empty() && !stem.is_empty() {
        walk(root, 0, stem, &mut out);
    }
    out
}

/// What the emulator calls this game's current state.  RomM's own names carry
/// a time, which the emulator's state menu does not look for.
fn active_name(rom: &Value, state: &Value) -> String {
    let extension = splitext(&or_empty(state.get("file_name"))).1.to_lowercase();
    let letters = extension.strip_prefix('.').unwrap_or("");
    let usable = !letters.is_empty()
        && letters.chars().count() <= 12
        && letters.chars().all(char::is_alphanumeric);
    let extension = if usable { &extension } else { ".state" };
    format!("{}{extension}", rom_stem(rom))
}

fn stamp(value: Option<&Value>) -> String {
    let text = or_empty(value);
    parse_iso(&text).map_or(text, iso)
}

fn public_state(row: &Value) -> Value {
    let shot = &row["screenshot"];
    let shot_id = int_of(shot.get("id"));
    let shot = (shot_id > 0 && !truthy(&shot["missing_from_fs"])).then(|| {
        json!({
            "id": shot_id,
            "file_name": or_empty(shot.get("file_name")),
            "size": int_of(shot.get("file_size_bytes")),
            "updated_at": stamp(shot.get("updated_at")),
        })
    });
    json!({
        "id": row["id"],
        "rom_id": row["rom_id"],
        "file_name": or_empty(row.get("file_name")),
        "emulator": or_empty(row.get("emulator")),
        "core": or_empty(row.get("core")),
        "size": int_of(row.get("file_size_bytes")),
        "created_at": stamp(row.get("created_at")),
        "updated_at": stamp(row.get("updated_at")),
        "favorite": truthy(&row["is_favorite"]),
        "public": truthy(&row["is_public"]),
        "labels": labels(row),
        "missing": truthy(&row["missing_from_fs"]),
        "screenshot": shot,
    })
}

impl Game<'_> {
    /// Where this game's emulator keeps its states, as EmuLibrary says.
    fn states_root(&self) -> Result<PathBuf, CommandError> {
        let root = or_empty(self.mapping.get("states_root"));
        if root.trim().is_empty() {
            return Err(refused(NO_FOLDER));
        }
        Ok(PathBuf::from(root.trim()))
    }
}

/// `GET /api/roms/{id}/states`.
pub fn states_from(core: &CoreState, rom_id: i64) -> Result<Value, CommandError> {
    let game = Game::open(core, rom_id)?;
    let launcher = or_empty(game.mapping.get("launcher"));
    let name = or_empty(game.mapping.get("launcher_name"));
    let mut out = json!({
        "rom_id": rom_id,
        "root": "",
        "launcher": launcher,
        "launcher_name": if name.is_empty() { &launcher } else { &name },
        "supported": false,
        "local": [],
        "server": [],
    });
    let Ok(root) = game.states_root() else {
        // "No folder is known" would send the reader looking for a setting
        // Ryujinx does not have.
        out["reason"] = json!(if launcher == "ryujinx" {
            "Ryujinx does not support save states. Its save data is synced from the Saves tab."
        } else {
            NO_FOLDER
        });
        return Ok(out);
    };
    out["root"] = json!(root);
    out["supported"] = json!(true);
    let local = local_states(&root, &rom_stem(&game.rom));
    let rows = local.iter().map(|state| {
        json!({
            "name": state.name,
            "path": state.path,
            "relative_path": state.path.strip_prefix(&root).unwrap_or(&state.path),
            "size": state.size,
            "mtime": state.modified,
        })
    });
    out["local"] = rows.collect();
    let mut rows = match game.client.states(rom_id) {
        Ok(rows) => rows,
        Err(error) => {
            out["error"] = json!(if error.status == 404 {
                "This RomM server has no save-state API."
            } else {
                &error.message
            });
            return Ok(out);
        }
    };
    rows.sort_by_key(|row| std::cmp::Reverse(or_empty(row.get("updated_at"))));
    let here = |name: &str| {
        let name = name.to_lowercase();
        local.iter().any(|state| state.name.to_lowercase() == name)
    };
    let server = rows.iter().enumerate().map(|(at, row)| {
        let mut item = public_state(row);
        // The newest one may be here under the emulator's own name.
        item["here"] = json!(
            here(&or_empty(row.get("file_name")))
                || (at == 0 && here(&active_name(&game.rom, row)))
        );
        item
    });
    out["server"] = server.collect();
    Ok(out)
}

fn writable<'a>(core: &'a CoreState, rom_id: i64) -> Result<(Game<'a>, PathBuf), CommandError> {
    emulation_core(&core.native, core.status.config())?;
    let game = Game::open(core, rom_id)?;
    let root = game.states_root()?;
    Ok((game, root))
}

/// One of this game's states on RomM.
pub(super) fn wanted(game: &Game, state_id: i64) -> Result<Value, CommandError> {
    let mut state = game.client.state(state_id).map_err(romm_said)?;
    if int_of(state.get("rom_id")) != game.id {
        return Err(refused("That save state belongs to a different game."));
    }
    state["id"] = json!(state_id);
    Ok(state)
}

/// Write a state into the emulator's folder, under the name its menu looks for.
fn bring(game: &Game, root: &Path, state: &Value) -> Result<Value, CommandError> {
    let response = game
        .client
        .open_state(int_of(state.get("id")))
        .map_err(romm_said)?;
    let kind = response.headers().get("content-type");
    let html = kind.is_some_and(|kind| kind.as_bytes().starts_with(b"text/html"));
    let content = read_all(
        response,
        "That save state is larger than RomMArcade will download.",
    )?;
    if content.is_empty() {
        return Err(refused("RomM returned an empty save state."));
    }
    let start = content.trim_ascii_start().to_ascii_lowercase();
    if html && (start.starts_with(b"<!doctype") || start.starts_with(b"<html")) {
        let message = "RomM returned a web page instead of the save state.";
        return Err(refused(message));
    }
    let name = active_name(&game.rom, state);
    let target = root.join(&name);
    let mut backup = PathBuf::new();
    if target.exists() {
        backup = back_up(&target).map_err(|error| {
            refused(format!("Could not back up the state that is here: {error}"))
        })?;
    }
    write_atomic(&target, &content)
        .map_err(|error| refused(format!("Could not write that save state: {error}")))?;
    set_time(&target, &or_empty(state.get("updated_at")));
    Ok(json!({
        "state_id": state["id"],
        "file": name,
        "path": target,
        "bytes": content.len(),
        "backup": backup,
        "root": root,
    }))
}

/// Put a state where RetroArch loads it from as it starts.
pub(super) fn stage(game: &Game, state: &Value, slot: u8) -> Result<Value, CommandError> {
    let root = game.states_root()?;
    let brought = bring(game, &root, state)?;
    let entry = root.join(format!("{}.state{slot}.entry", rom_stem(&game.rom)));
    let put = || -> std::io::Result<()> {
        if entry.exists() {
            back_up(&entry)?;
        }
        let content = std::fs::read(or_empty(brought.get("path")))?;
        write_atomic(&entry, &content)
    };
    put().map_err(|error| refused(format!("Could not prepare that save state: {error}")))?;
    Ok(json!({
        "id": state["id"], "file": brought["file"], "path": brought["path"], "entry": entry,
        "entry_slot": slot,
    }))
}

/// `POST /api/roms/{id}/states/{state}/download`.
pub fn download_from(core: &CoreState, rom_id: i64, state_id: i64) -> Result<Value, CommandError> {
    let (game, root) = writable(core, rom_id)?;
    bring(&game, &root, &wanted(&game, state_id)?)
}

/// `POST /api/roms/{id}/states/clear`: move this game's states aside, so the
/// emulator starts from its battery save.
pub fn clear_from(core: &CoreState, rom_id: i64) -> Result<Value, CommandError> {
    let (game, root) = writable(core, rom_id)?;
    let mut cleared = Vec::new();
    let mut folder = PathBuf::new();
    for state in local_states(&root, &rom_stem(&game.rom)) {
        let moved = backup_name(&root, &state.name).and_then(|target| {
            folder = target.parent().unwrap_or(&root).to_path_buf();
            std::fs::rename(&state.path, target)
        });
        moved.map_err(|error| {
            let name = &state.name;
            refused(format!(
                "Could not move {name} out of the state folder: {error}"
            ))
        })?;
        cleared.push(state.name);
    }
    Ok(json!({"root": root, "cleared": cleared, "backup": folder}))
}

/// `POST /api/roms/{id}/states/upload`: one of the states the list shows.
pub fn upload_from(core: &CoreState, rom_id: i64, name: &str) -> Result<Value, CommandError> {
    let (game, root) = writable(core, rom_id)?;
    let local = local_states(&root, &rom_stem(&game.rom));
    let state = local
        .into_iter()
        .find(|state| state.name == name.trim())
        .ok_or_else(|| refused("That save state is no longer on this machine."))?;
    if state.size > MAX_UPLOAD {
        let message = "That save state is larger than RomMArcade will upload.";
        return Err(refused(message));
    }
    let content = std::fs::read(&state.path)
        .map_err(|error| refused(format!("That save state could not be read: {error}")))?;
    if content.is_empty() {
        return Err(refused("That save state is empty."));
    }
    let params = [
        ("rom_id", rom_id.to_string()),
        ("emulator", or_empty(game.mapping.get("launcher"))),
        ("core", or_empty(game.mapping.get("core"))),
    ];
    let stored = game
        .client
        .upload_asset("state", &params, &state.name, &content)
        .map_err(romm_said)?;
    Ok(json!({
        "file": state.name,
        "path": state.path,
        "bytes": content.len(),
        "state": public_state(&stored),
    }))
}

type Core<'a> = tauri::State<'a, Arc<CoreState>>;
type Answer = Result<Value, CommandError>;

#[tauri::command]
pub async fn core_rom_states(core: Core<'_>, rom: i64) -> Answer {
    away(core, move |core| states_from(core, rom)).await
}

#[tauri::command]
pub async fn core_state_download(core: Core<'_>, rom: i64, state: i64) -> Answer {
    away(core, move |core| download_from(core, rom, state)).await
}

#[tauri::command]
pub async fn core_states_clear(core: Core<'_>, rom: i64) -> Answer {
    away(core, move |core| clear_from(core, rom)).await
}

#[tauri::command]
pub async fn core_state_upload(core: Core<'_>, rom: i64, body: Value) -> Answer {
    away(core, move |core| {
        upload_from(core, rom, &or_empty(body.get("name")))
    })
    .await
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn states_are_found_below_a_core_folder_and_nothing_else_is() {
        let root = std::env::temp_dir().join(format!("rommarcade-states-{}", uuid::Uuid::new_v4()));
        for name in [
            "Game.state",
            "Snes9x/Game.state1",
            "Snes9x/Game.state1.png",
            "Snes9x/Game.state9.entry",
            "Snes9x/Game 2.state",
            ".rommarcade/backups/Game.state",
            "a/b/c/Game.state2",
        ] {
            write_atomic(&root.join(name), b"x").unwrap();
        }
        let found = local_states(&root, "Game");
        let names: Vec<_> = found.iter().map(|state| state.name.as_str()).collect();
        assert_eq!(names, ["Game.state", "Game.state1"]);
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn a_state_takes_the_name_the_emulator_looks_for() {
        let rom = json!({"fs_name": "Game.sfc", "files": []});
        let name = |file: &str| active_name(&rom, &json!({"file_name": file}));
        assert_eq!(name("Game [2026-11-26].State1"), "Game.state1");
        assert_eq!(name("odd.a b"), "Game.state");
        assert_eq!(name(""), "Game.state");
    }
}
