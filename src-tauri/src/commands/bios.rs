//! The BIOS files on this computer, as a platform's emulator needs them.

use std::path::{Path, PathBuf};
use std::sync::Arc;

use serde_json::{json, Value};

use super::core::{
    emulation_bios_from, emulation_bios_root, emulation_core, int_of, or_empty, CommandError,
    CoreState,
};
use super::emulation::{away, platform_mapping, refusal};
use super::platforms::platforms;
use super::uploads::send_firmware;
use crate::native::service::NativeService;

/// What a platform's BIOS panel is about.
struct Place {
    slug: String,
    launcher: String,
    /// The BIOS folder every system shares, and this platform's part of it.
    root: String,
    folder: String,
    files: Vec<Value>,
    required: Vec<String>,
    missing: Vec<String>,
    /// What the platform list says is missing.
    listed: Value,
    /// Catalogue regions for this platform, keyed by lowercased file name.
    regions: std::collections::HashMap<String, String>,
}

impl Place {
    fn open(core: &CoreState, platform: i64) -> Result<Self, CommandError> {
        if platform <= 0 {
            return Err(CommandError::new(400, "A platform_id is required."));
        }
        let rows = platforms(core)?;
        let row = rows
            .iter()
            .find(|row| int_of(row.get("id")) == platform)
            .ok_or_else(|| CommandError::new(404, "No such platform in this RomM library."))?;
        let mut slug = or_empty(row.get("fs_slug"));
        if slug.is_empty() {
            slug = or_empty(row.get("slug"));
        }
        let root = emulation_bios_root(&core.native);
        let mut place = Place {
            launcher: or_empty(row["local"].get("launcher")),
            folder: root.clone(),
            files: Vec::new(),
            required: Vec::new(),
            missing: Vec::new(),
            listed: row["local"]["bios_missing"].clone(),
            regions: core.native.platform_bios_regions(&slug),
            slug,
            root,
        };
        let own = Path::new(&place.root).join(&place.slug);
        if !place.root.is_empty() && !place.slug.is_empty() && own.is_dir() {
            place.folder = own.to_string_lossy().into_owned();
        }
        let config = core.status.config();
        // The folder can still be listed when the scan cannot run.
        let scan = emulation_bios_from(&core.native, config, &place.slug, &place.launcher)
            .unwrap_or_else(|error| {
                println!("rommarcade: BIOS scan of {}: {}", place.slug, error.error);
                Value::Null
            });
        let groups = scan["groups"].as_array().into_iter().flatten();
        for file in groups.flat_map(|group| group["files"].as_array().into_iter().flatten()) {
            let name = or_empty(file.get("name"));
            let checked = or_empty(file.get("status"));
            let status = match checked.as_str() {
                "valid" | "present_unverified" => "present",
                "" => "missing",
                other => other,
            };
            if file["required"] == true {
                place.required.push(name.clone());
                if status != "present" {
                    place.missing.push(name.clone());
                }
            }
            let region = place.regions.get(&name.trim().to_lowercase()).cloned();
            let mut entry = json!({
                "name": name,
                "status": status,
                "path": or_empty(file["found"].get("path")),
                "hash_status": file["status"],
            });
            if let Some(region) = region {
                entry["region"] = json!(region);
            }
            place.files.push(entry);
        }
        Ok(place)
    }

    fn answer(&self) -> Value {
        let row = |path: &Path| {
            let size = std::fs::metadata(path).ok().filter(|meta| meta.is_file())?;
            let name = path.file_name()?.to_string_lossy().into_owned();
            let region = self.regions.get(&name.to_lowercase()).cloned();
            let mut file =
                json!({"name": name, "path": path.to_string_lossy(), "size": size.len()});
            if let Some(region) = region {
                file["region"] = json!(region);
            }
            Some(file)
        };
        let mut paths: Vec<PathBuf> = Vec::new();
        if !self.folder.is_empty() {
            if let Ok(entries) = std::fs::read_dir(&self.folder) {
                paths.extend(entries.flatten().map(|entry| entry.path()));
            }
            paths.sort();
            for name in &self.required {
                let shared = Path::new(&self.root).join(name);
                if !paths.contains(&shared) {
                    paths.push(shared);
                }
            }
        }
        let files: Vec<Value> = paths.iter().filter_map(|path| row(path)).collect();
        json!({
            "platform": self.slug,
            "folder": self.folder,
            "files": files,
            "bios_status": self.files,
            "bios_required": self.required,
            "bios_missing": self.missing,
            "bios_folder": self.root,
        })
    }

    /// A file of this platform's folder by its bare name, wherever links lead.
    fn file(&self, name: &str) -> Result<PathBuf, CommandError> {
        if self.root.is_empty() {
            return Err(CommandError::new(409, "No BIOS folder is set."));
        }
        let gone = || CommandError::new(404, format!("{name} is not in the BIOS folder."));
        let root = Path::new(&self.root).canonicalize().map_err(|_| gone())?;
        let path = Path::new(&self.folder).join(name);
        let path = path.canonicalize().map_err(|_| gone())?;
        if !path.starts_with(root) {
            return Err(CommandError::new(
                400,
                "That file is outside the BIOS folder.",
            ));
        }
        if !path.is_file() {
            return Err(gone());
        }
        Ok(path)
    }
}

/// Attach the catalogue's region to each BIOS file row that names a known
/// file.  Rows that already carry one are left alone.
pub(crate) fn add_bios_regions(native: &NativeService, platform: &str, rows: &mut [Value]) {
    for row in rows {
        let Some(entry) = row.as_object_mut() else {
            continue;
        };
        if entry.contains_key("region") {
            continue;
        }
        let Some(name) = entry
            .get("file_name")
            .and_then(Value::as_str)
            .or_else(|| entry.get("name").and_then(Value::as_str))
        else {
            continue;
        };
        if let Some(region) = native.bios_region(platform, name) {
            entry.insert("region".into(), json!(region));
        }
    }
}

/// The platform and bare file name a request is about.
fn asked(body: &Value, action: &str) -> Result<(i64, String), CommandError> {
    let platform = int_of(body.get("platform_id"));
    let name = or_empty(body.get("name")).trim().to_string();
    if platform <= 0 || name.is_empty() {
        return Err(CommandError::new(
            400,
            format!("Choose a BIOS file to {action}."),
        ));
    }
    if name.contains(['/', '\\']) || name == "." || name == ".." {
        return Err(CommandError::new(400, "That is not a BIOS file name."));
    }
    Ok((platform, name))
}

/// `GET /api/bios/local/{platform}`.
pub fn local_from(core: &CoreState, platform: i64) -> Result<Value, CommandError> {
    let place = Place::open(core, platform)?;
    let mut answer = place.answer();
    // The platform list has these too, but keeps them for minutes, and files
    // come and go without this app.
    let now = platform_mapping(&core.native, core.status.config(), &place.slug, None);
    if let Ok(Some(now)) = now {
        for key in ["bios_status", "bios_required", "bios_missing"] {
            answer[key] = match &now[key] {
                Value::Array(rows) => json!(rows),
                _ => json!([]),
            };
        }
        if answer["bios_missing"] != place.listed {
            core.emulation.changed();
        }
    }
    Ok(answer)
}

/// `POST /api/bios/local/upload`: one of those files into RomM.
pub fn upload_from(core: &CoreState, body: &Value) -> Result<Value, CommandError> {
    let (platform, name) = asked(body, "upload")?;
    let place = Place::open(core, platform)?;
    let wanted = or_empty(body.get("path")).trim().to_string();
    let path = if wanted.is_empty() {
        place.file(&name)?
    } else {
        // An emulator may keep a file in a folder of its own.  Only what the
        // scan of this platform found may be read there.
        let wanted = Path::new(&wanted).canonicalize().ok();
        let listed = place.files.iter().any(|file| {
            let path = or_empty(file.get("path"));
            !path.is_empty() && Path::new(&path).canonicalize().ok() == wanted
        });
        wanted
            .filter(|path| listed && path.is_file())
            .ok_or_else(|| {
                CommandError::new(400, "That file is not one of this platform's BIOS files.")
            })?
    };
    let mut out = send_firmware(core, platform, &name, &path)?;
    out["local"] = place.answer();
    Ok(out)
}

/// `POST /api/bios/local/delete`.
pub fn delete_from(core: &CoreState, body: &Value) -> Result<Value, CommandError> {
    let (platform, name) = asked(body, "delete")?;
    let place = Place::open(core, platform)?;
    if place.folder == place.root && !place.root.is_empty() && !place.required.contains(&name) {
        return Err(CommandError::new(
            400,
            "Only this emulator's required BIOS files can be deleted from the shared BIOS folder.",
        ));
    }
    place.file(&name)?;
    // The entry itself: a link goes, the file it points to stays.
    std::fs::remove_file(Path::new(&place.folder).join(&name))
        .map_err(|error| CommandError::new(500, format!("{name} could not be deleted: {error}")))?;
    core.emulation.changed();
    local_from(core, platform)
}

/// `POST /api/bios/repair`: copy files found elsewhere to where the emulator
/// looks.
pub fn repair_from(core: &CoreState, body: &Value) -> Result<Value, CommandError> {
    let place = Place::open(core, int_of(body.get("platform_id")))?;
    let mut request = json!({"platform": place.slug, "dry_run": false});
    if !place.launcher.is_empty() {
        request["emulator"] = json!(place.launcher);
    }
    let answer = emulation_core(&core.native, core.status.config())?
        .call("bios.repair", &request)
        .map_err(|error| refusal(error, "repair the BIOS files"))?;
    core.emulation.changed();
    Ok(answer)
}

#[tauri::command]
pub async fn core_bios_local(
    core: tauri::State<'_, Arc<CoreState>>,
    platform: i64,
) -> Result<Value, CommandError> {
    away(core, move |core| local_from(core, platform)).await
}

#[tauri::command]
pub async fn core_bios_local_upload(
    core: tauri::State<'_, Arc<CoreState>>,
    body: Value,
) -> Result<Value, CommandError> {
    away(core, move |core| upload_from(core, &body)).await
}

#[tauri::command]
pub async fn core_bios_local_delete(
    core: tauri::State<'_, Arc<CoreState>>,
    body: Value,
) -> Result<Value, CommandError> {
    away(core, move |core| delete_from(core, &body)).await
}

#[tauri::command]
pub async fn core_bios_repair(
    core: tauri::State<'_, Arc<CoreState>>,
    body: Value,
) -> Result<Value, CommandError> {
    away(core, move |core| repair_from(core, &body)).await
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::commands::core::tests::temp_dir;

    #[test]
    fn only_files_of_the_folder_are_touched() {
        let root = temp_dir("bios");
        std::fs::create_dir_all(root.join("psx")).unwrap();
        std::fs::write(root.join("psx/a.bin"), "1234").unwrap();
        std::fs::write(root.join("shared.bin"), "12").unwrap();
        let place = Place {
            slug: "psx".into(),
            launcher: String::new(),
            root: root.to_string_lossy().into_owned(),
            folder: root.join("psx").to_string_lossy().into_owned(),
            files: Vec::new(),
            required: vec!["shared.bin".into(), "gone.bin".into()],
            missing: vec!["gone.bin".into()],
            listed: Value::Null,
            regions: [("a.bin".to_string(), "US".to_string())]
                .into_iter()
                .collect(),
        };
        let answer = place.answer();
        let names: Vec<&str> = answer["files"]
            .as_array()
            .unwrap()
            .iter()
            .map(|file| file["name"].as_str().unwrap())
            .collect();
        assert_eq!(names, ["a.bin", "shared.bin"]);
        assert_eq!(answer["files"][0]["region"], json!("US"));
        assert!(answer["files"][1].get("region").is_none());
        assert!(place.file("a.bin").is_ok());
        assert_eq!(place.file("gone.bin").unwrap_err().status, 404);
        assert_eq!(place.file("../../x").unwrap_err().status, 404);
        for name in ["../a", "a\\b", "..", ""] {
            let body = json!({"platform_id": 1, "name": name});
            assert_eq!(asked(&body, "delete").unwrap_err().status, 400, "{name}");
        }
    }
}
