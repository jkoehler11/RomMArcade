//! What the game page can do besides playing: read the scores, patch the game
//! and find out why it does not start.

use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::sync::Arc;

use serde_json::{json, Value};

use super::core::{active_client, fetch_detail_rom, int_of, media_upload_body, or_empty};
use super::core::{CommandError, CoreState};
use super::emulation::away;
use super::{platforms, saves, uploads};
use crate::domain::config::truthy;
use crate::domain::downloads::{free_bytes, looks_like_html};
use crate::domain::library::splitext;
use crate::domain::romm::Response;
use crate::domain::saves::iso;
use crate::domain::{highscores, paths, scores, troubleshoot};

const PATCH_LIMIT: usize = 64 * 1024 * 1024;
/// What has to stay free on the disk a patched game is written to.
const RESERVE: u64 = 1024 * 1024 * 1024;

type Answer = Result<Value, CommandError>;

/// `GET /api/roms/{id}/troubleshoot`.
pub fn troubleshoot_from(core: &CoreState, rom_id: i64) -> Answer {
    let rom = platforms::rom_from(core, rom_id)?;
    let log = paths::data_dir().join("launcher.log");
    Ok(json!({"checks": troubleshoot::collect(&rom, &log)}))
}

/// `GET /api/roms/{id}/highscores`: read from this machine's own MAME files.
pub fn highscores_from(core: &CoreState, rom_id: i64) -> Answer {
    let store = core.status.config();
    let rom = fetch_detail_rom(core, &active_client(store)?, rom_id)?;
    let config = store.get();
    let resources = core.native.resource_dir();
    let resources = resources.as_deref();
    let enabled = config.pointer("/highscores/enabled") != Some(&json!(false));
    let name = highscores::game_name(&rom, &config);
    let supported = !name.is_empty() && highscores::is_supported(&name, &config, resources);
    let section = config.get("highscores").filter(|value| value.is_object());
    let decoder = enabled
        .then(|| highscores::find_decoder(section, &paths::data_dir()))
        .flatten();
    let mut out = json!({
        "rom_id": rom_id,
        "game": name,
        "supported": supported,
        "enabled": enabled,
        "state": "unsupported",
        "reason": "",
        "decoder": decoder.as_ref().map_or(json!({"installed": false}), |tool| tool.as_public()),
        "source": {},
        "tables": [],
        "fields": [],
    });
    let mut stop = |state: &str, reason: &str| {
        out["state"] = json!(state);
        out["reason"] = json!(reason);
        Ok(out.clone())
    };
    if !enabled {
        return stop("unsupported", "High scores are turned off in the settings.");
    }
    if name.is_empty() {
        return stop(
            "unsupported",
            "This game has no file name to match a MAME machine against.",
        );
    }
    if !supported {
        return stop(
            "unsupported",
            "hi2txt has no description for this machine, so its scores cannot be read.",
        );
    }
    // RetroArch's MAME and FBNeo cores keep scores among their saves, so every
    // save folder of the platform counts.
    let locations = saves::inventory_of(core, &rom, "", "").locations;
    let roots: Vec<PathBuf> = locations
        .iter()
        .map(|row| or_empty(row.get("path")).trim().to_string())
        .filter(|path| !path.is_empty())
        .map(PathBuf::from)
        .collect();
    let Some(file) = scores::find_file(&name, &roots) else {
        return stop(
            "no-file",
            "MAME has not saved a high score for this machine yet. \
             Play and finish a game, then come back.",
        );
    };
    let meta = file.metadata().ok();
    let last = |path: Option<&Path>| {
        let name = path.and_then(Path::file_name).unwrap_or_default();
        name.to_string_lossy().into_owned()
    };
    let modified = meta.as_ref().and_then(|meta| meta.modified().ok());
    let modified = modified.and_then(|at| at.duration_since(std::time::UNIX_EPOCH).ok());
    out["source"] = json!({
        "name": last(Some(&file)),
        "path": file,
        "folder": last(file.parent()),
        "size": meta.map_or(0, |meta| meta.len()),
        "modified": modified.map_or(String::new(), |at| iso(at.as_secs_f64())),
    });
    let Some(decoder) = decoder else {
        out["state"] = json!("no-decoder");
        out["reason"] = json!(
            "hi2txt is not installed on this machine, so the saved scores cannot be decoded."
        );
        return Ok(out);
    };
    let read = scores::decode(&decoder, &file, &name);
    out["state"] = json!(if read.tables.is_empty() {
        "unreadable"
    } else {
        "ok"
    });
    if read.tables.is_empty() {
        out["reason"] = json!(if read.error.is_empty() {
            "hi2txt found no score table in this file."
        } else {
            &read.error
        });
    }
    out["tables"] = json!(read.tables);
    out["fields"] = json!(read.fields);
    Ok(out)
}

/// The part of a name after any folder, whichever way its slashes lean.
fn base_name(name: &str) -> &str {
    name.rsplit(['/', '\\']).next().unwrap_or("").trim()
}

/// What the patched file is called: the game's extension always stays.
fn patched_name(game: &str, patch: &str, wanted: &str) -> String {
    let (stem, end) = splitext(base_name(game));
    let wanted = splitext(base_name(wanted)).0;
    if matches!(wanted.as_str(), "" | "." | "..") {
        let patch = splitext(base_name(patch)).0;
        format!("{stem} (patched-{patch}){end}")
    } else {
        format!("{wanted}{end}")
    }
}

/// Where a patched file lands: beside the platform's games, else Downloads.
fn patch_folder(rom: &Value) -> Result<PathBuf, CommandError> {
    let folder = or_empty(rom.get("patch_folder"));
    if !folder.is_empty() {
        return Ok(folder.into());
    }
    let folder = paths::home_dir().join("Downloads");
    std::fs::create_dir_all(&folder).map_err(|error| {
        let message = format!("There is no writable folder for the patched file: {error}");
        CommandError::new(409, message)
    })?;
    Ok(folder)
}

/// Write the patched game to `part`, whole or not at all.
fn receive(mut answer: Response, part: &Path, folder: &Path) -> Result<u64, CommandError> {
    let bad = |message: &str| CommandError::new(502, message);
    let expected = answer.content_length().unwrap_or(0);
    let free = free_bytes(&part.to_string_lossy());
    if expected > 0 && free.is_some_and(|free| free < expected + RESERVE) {
        let message = format!(
            "Not enough free space in {} for {} MB.",
            folder.display(),
            expected / (1024 * 1024)
        );
        return Err(CommandError::new(409, message));
    }
    let unwritten = |error| bad(&format!("The patched file could not be written: {error}"));
    let mut file = std::fs::File::create(part).map_err(unwritten)?;
    let mut buffer = vec![0; 1024 * 1024];
    let mut written = 0;
    loop {
        let count = answer
            .read(&mut buffer)
            .map_err(|_| bad("RomM did not send the whole patched file."))?;
        if count == 0 {
            break;
        }
        if written == 0 && looks_like_html(&buffer[..count.min(512)]) {
            return Err(bad("RomM answered with a web page, not the patched file."));
        }
        file.write_all(&buffer[..count]).map_err(unwritten)?;
        written += count as u64;
    }
    if written == 0 {
        return Err(bad("RomM returned an empty patched file."));
    }
    if expected > 0 && written != expected {
        return Err(bad("RomM did not send the whole patched file."));
    }
    file.sync_all().map_err(unwritten)?;
    Ok(written)
}

/// `POST /api/roms/{id}/patch`: RomM applies the patch and this machine keeps
/// the result.  RomM's own library changes only with `add_to_romm`.
pub fn patch_from(core: &Arc<CoreState>, rom_id: i64, body: &Value) -> Answer {
    let refused = |message: &str| CommandError::new(400, message);
    let rom = platforms::rom_from(core, rom_id)?;
    let file_of = |id: i64, kind: &str| {
        let mut files = rom["files"].as_array().into_iter().flatten();
        files.find(|file| {
            let category = or_empty(file.get("category"));
            let category = if category.is_empty() {
                "game"
            } else {
                &category
            };
            id > 0 && int_of(file.get("id")) == id && category == kind
        })
    };
    let base = file_of(int_of(body.get("file_id")), "game")
        .ok_or_else(|| refused("Choose a game file that belongs to this title."))?;
    let from_library = !body["patch_file_id"].is_null();
    let sent = body["patch"]
        .as_object()
        .is_some_and(|patch| !patch.is_empty());
    if from_library == sent {
        return Err(refused(
            "Send exactly one patch: a library patch file or an uploaded file.",
        ));
    }
    let mut fields = Vec::new();
    let (patch_name, content) = if from_library {
        let id = int_of(body.get("patch_file_id"));
        let patch = file_of(id, "patch")
            .ok_or_else(|| refused("That patch file is not one of this game's patch files."))?;
        fields.push(("patch_file_id", id.to_string()));
        (or_empty(patch.get("file_name")), None)
    } else {
        let (name, content) = media_upload_body(&body["patch"], PATCH_LIMIT, "patch")?;
        (name, Some(content))
    };
    let wanted = or_empty(body.get("output_name"));
    let name = patched_name(&or_empty(base.get("file_name")), &patch_name, &wanted);
    if !base_name(&wanted).is_empty() {
        fields.push(("output_file_name", splitext(&name).0));
    }
    let mut member = or_empty(body.get("archive_member")).trim().to_string();
    if member.is_empty() {
        // RomM wants the name even of an archive's only file.
        if let Some([only]) = base["archive_members"].as_array().map(Vec::as_slice) {
            member = only.as_str().unwrap_or("").to_string();
        }
    }
    if !member.is_empty() {
        fields.push(("archive_member_name", member));
    }
    let folder = patch_folder(&rom)?;
    let target = folder.join(&name);
    if target.exists() {
        let message = format!(
            "{name} already exists in {}; choose another name.",
            folder.display()
        );
        return Err(CommandError::new(409, message));
    }
    let patch = content
        .as_deref()
        .map(|content| (patch_name.as_str(), content));
    let answer = active_client(core.status.config())?
        .patch_rom(int_of(base.get("id")), &fields, patch)
        .map_err(CommandError::from_romm)?;
    let validated = answer.headers().get("X-Patch-Validated");
    let validated = validated.is_none_or(|value| !value.as_bytes().eq_ignore_ascii_case(b"false"));
    let part = folder.join(format!(".{name}.part"));
    let written = receive(answer, &part, &folder).and_then(|written| {
        std::fs::rename(&part, &target).map_err(|error| {
            let message = format!("The patched file could not be written: {error}");
            CommandError::new(502, message)
        })?;
        Ok(written)
    });
    let written = written.inspect_err(|_| {
        let _ = std::fs::remove_file(&part);
    })?;
    let mut out = json!({
        "file": target,
        "folder": folder,
        "bytes": written,
        "validated": validated,
        "rom_id": rom_id,
        "patch": patch_name,
        "romm": null,
    });
    if truthy(&body["add_to_romm"]) {
        let platform = or_empty(rom.get("platform_fs_slug"));
        let added = std::fs::File::open(&target)
            .map_err(|error| CommandError::new(500, error.to_string()))
            .and_then(|mut file| {
                uploads::receive_rom(core, &platform, &name, "", written, &mut file)
            });
        out["romm"] = added.map_err(|mut error| {
            error.error = format!(
                "The patched game is at {}, but adding it to RomM failed: {}",
                target.display(),
                error.error
            );
            error
        })?;
    }
    Ok(out)
}

type Core<'a> = tauri::State<'a, Arc<CoreState>>;

#[tauri::command]
pub async fn core_rom_troubleshoot(core: Core<'_>, rom: i64) -> Answer {
    away(core, move |core| troubleshoot_from(core, rom)).await
}

#[tauri::command]
pub async fn core_rom_highscores(core: Core<'_>, rom: i64) -> Answer {
    away(core, move |core| highscores_from(core, rom)).await
}

#[tauri::command]
pub async fn core_rom_patch(core: Core<'_>, rom: i64, body: Value) -> Answer {
    away(core, move |core| patch_from(core, rom, &body)).await
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_patched_file_keeps_the_games_extension_and_stays_in_its_folder() {
        let name = |wanted: &str| patched_name("Game (USA).sfc", "fix.v2.ips", wanted);
        assert_eq!(name(""), "Game (USA) (patched-fix.v2).sfc");
        assert_eq!(name("Mine.ips"), "Mine.sfc");
        assert_eq!(name("../../etc/Mine"), "Mine.sfc");
        assert_eq!(name("C:\\x\\.."), "Game (USA) (patched-fix.v2).sfc");
        assert_eq!(patched_name("../a.nes", "x/y.bps", ""), "a (patched-y).nes");
    }
}
