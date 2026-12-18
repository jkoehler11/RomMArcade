//! Naming and path rules for installed games and firmware, ported from
//! `rommarcade/naming.py`.  One place every install path shares.

use serde_json::Value;

pub const MEDIA_CATEGORIES: [&str; 4] = ["manual", "walkthrough", "screenshot", "soundtrack"];
pub const ADDENDA_CATEGORIES: [&str; 2] = ["patch", "update"];

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct InstallError {
    pub message: String,
    pub payload: Value,
}

impl InstallError {
    pub fn new(message: impl Into<String>) -> Self {
        InstallError {
            message: message.into(),
            payload: Value::Null,
        }
    }

    pub fn with_payload(message: impl Into<String>, payload: Value) -> Self {
        InstallError {
            message: message.into(),
            payload,
        }
    }
}

impl std::fmt::Display for InstallError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.message)
    }
}

impl std::error::Error for InstallError {}

pub fn truthy(value: Option<&Value>) -> bool {
    crate::domain::config::truthy(value.unwrap_or(&Value::Null))
}

fn text(value: Option<&Value>) -> String {
    value.and_then(Value::as_str).unwrap_or("").to_string()
}

/// The ROM's own files, without documents or soundtrack tracks.
pub fn game_files(rom: &Value) -> Vec<Value> {
    let Some(files) = rom.get("files").and_then(Value::as_array) else {
        return Vec::new();
    };
    files
        .iter()
        .filter(|file| file.is_object())
        .filter(|file| {
            let category = file
                .get("category")
                .and_then(Value::as_str)
                .filter(|value| !value.is_empty())
                .unwrap_or("game");
            !MEDIA_CATEGORIES.contains(&category) && !ADDENDA_CATEGORIES.contains(&category)
        })
        .cloned()
        .collect()
}

pub fn rom_file(rom: &Value) -> Option<Value> {
    let files = game_files(rom);
    let top: Vec<Value> = files
        .iter()
        .filter(|file| truthy(file.get("is_top_level")))
        .cloned()
        .collect();
    if top.is_empty() {
        files.into_iter().next()
    } else {
        top.into_iter().next()
    }
}

/// True when the game is a tree, not one file (a folder, or one archive whose
/// `files` list holds every member).
pub fn is_multi_file(rom: &Value) -> bool {
    truthy(rom.get("has_multiple_files")) || game_files(rom).len() > 1
}

pub fn sanitize_name(name: &str) -> String {
    let cleaned: String = name
        .replace('\0', "")
        .replace(['/', '\\'], "-")
        .trim()
        .to_string();
    let cleaned = cleaned.trim_start_matches('.');
    if cleaned.is_empty() {
        "rom".to_string()
    } else {
        cleaned.to_string()
    }
}

pub fn rom_target_name(rom: &Value) -> String {
    if is_multi_file(rom) {
        let stem = [
            rom.get("fs_name_no_ext"),
            rom.get("fs_name"),
            rom.get("name"),
        ]
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .find(|value| !value.is_empty())
        .map(|value| value.to_string())
        .unwrap_or_else(|| {
            format!(
                "rom-{}",
                rom.get("id").map(|v| v.to_string()).unwrap_or_default()
            )
        });
        return sanitize_name(&stem);
    }
    let file_info = rom_file(rom).unwrap_or(Value::Null);
    let name = [
        file_info.get("file_name"),
        rom.get("fs_name"),
        rom.get("file_name"),
    ]
    .into_iter()
    .flatten()
    .filter_map(Value::as_str)
    .find(|value| !value.is_empty())
    .map(|value| value.to_string());
    match name {
        Some(found) => sanitize_name(&found),
        None => {
            let base = [rom.get("name")]
                .into_iter()
                .flatten()
                .filter_map(Value::as_str)
                .find(|value| !value.is_empty())
                .map(|value| value.to_string())
                .unwrap_or_else(|| {
                    format!(
                        "rom-{}",
                        rom.get("id").map(|v| v.to_string()).unwrap_or_default()
                    )
                });
            let extension = text(rom.get("fs_extension"));
            let combined = if extension.is_empty() {
                base
            } else {
                format!("{base}.{extension}")
            };
            sanitize_name(&combined)
        }
    }
}

pub fn install_path(rom: &Value, mapping: &Value) -> Result<String, InstallError> {
    let directory = text(mapping.get("path"));
    if directory.is_empty() {
        let name = mapping
            .get("name")
            .and_then(Value::as_str)
            .filter(|value| !value.is_empty())
            .unwrap_or("this platform");
        return Err(InstallError::new(format!(
            "No game folder is set for {name}. Choose where games should be stored in Settings, Emulators."
        )));
    }
    Ok(std::path::Path::new(&directory)
        .join(rom_target_name(rom))
        .to_string_lossy()
        .to_string())
}

pub fn bios_target(firmware: &Value, bios_root: &str) -> String {
    let mut relative = text(firmware.get("file_path"))
        .replace('\\', "/")
        .trim_start_matches('/')
        .to_string();
    if let Some(rest) = relative.strip_prefix("bios/") {
        relative = rest.to_string();
    } else if relative == "bios" {
        relative.clear();
    }
    let mut path = std::path::PathBuf::from(bios_root);
    for part in relative.split('/') {
        if part.is_empty() || part == "." || part == ".." {
            continue;
        }
        path.push(part);
    }
    let file_name = firmware
        .get("file_name")
        .and_then(Value::as_str)
        .filter(|value| !value.is_empty())
        .unwrap_or("firmware.bin");
    path.push(sanitize_name(file_name));
    path.to_string_lossy().to_string()
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn a_game_with_a_manual_is_still_a_single_file_install() {
        let rom = json!({
            "id": 4,
            "name": "Mario",
            "fs_name": "Mario.nes",
            "files": [
                {"file_name": "Mario.nes", "is_top_level": true, "category": "game"},
                {"file_name": "manual.pdf", "is_top_level": true, "category": "manual"},
                {"file_name": "track.flac", "is_top_level": false, "category": "soundtrack"},
                {"file_name": "patch.ips", "is_top_level": true, "category": "patch"}
            ]
        });
        assert!(!is_multi_file(&rom));
        assert_eq!(rom_target_name(&rom), "Mario.nes");
        assert_eq!(rom_file(&rom).unwrap()["file_name"], json!("Mario.nes"));
    }

    #[test]
    fn a_folder_and_a_single_archive_of_many_members_target_their_stem_folder() {
        let folder = json!({
            "id": 9, "name": "Xbox Rip", "fs_name": "Xbox Rip", "has_multiple_files": true,
            "files": [{"file_name": "default.xbe", "is_top_level": true}]
        });
        assert!(is_multi_file(&folder));
        assert_eq!(rom_target_name(&folder), "Xbox Rip");
        let archive = json!({
            "id": 10, "name": "Xbox Rip", "fs_name": "Xbox Rip.zip", "fs_name_no_ext": "Xbox Rip",
            "files": [
                {"file_name": "a.bin", "is_top_level": true},
                {"file_name": "b.bin", "is_top_level": true}
            ]
        });
        assert!(is_multi_file(&archive));
        assert_eq!(rom_target_name(&archive), "Xbox Rip");
    }

    #[test]
    fn sanitize_name_removes_path_separators_and_leading_dots() {
        assert_eq!(sanitize_name("../evil/game\\x"), "-evil-game-x");
        assert_eq!(sanitize_name("..."), "rom");
        assert_eq!(sanitize_name("Mario (USA).nes"), "Mario (USA).nes");
    }

    #[test]
    fn bios_target_mirrors_file_path_under_the_bios_root() {
        let item = json!({"file_path": "bios/dreamcast", "file_name": "dc_boot.bin"});
        assert_eq!(
            std::path::Path::new(&bios_target(&item, "/emu/bios")),
            std::path::Path::new("/emu/bios")
                .join("dreamcast")
                .join("dc_boot.bin")
        );
        let plain = json!({"file_path": "", "file_name": "mcpx_1.0.bin"});
        assert_eq!(
            std::path::Path::new(&bios_target(&plain, "/emu/bios")),
            std::path::Path::new("/emu/bios").join("mcpx_1.0.bin")
        );
    }
}
