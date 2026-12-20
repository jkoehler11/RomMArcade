//! High-score decoder discovery, ported from `rommarcade/highscores.py`
//! (`HighScores.status` and the hi2txt lookup it answers with).
//!
//! The interface only reports what this machine *would* decode with: the
//! hi2txt jar or executable found in the operator's setting, `ROMARCADE_HI2TXT`,
//! the app's data folder or `PATH`, the Java runtime behind a jar, how many
//! definition files sit beside it and how many MAME machines hi2txt supports
//! (the bundled names list).

use std::collections::BTreeSet;
use std::path::{Path, PathBuf};

use serde_json::{json, Value};

use crate::domain::config::ConfigStore;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Decoder {
    pub command: Vec<String>,
    pub definitions: String,
    pub hiscore_dat: String,
    pub label: String,
    pub kind: String,
}

impl Decoder {
    pub fn as_public(&self) -> Value {
        json!({
            "installed": true,
            "label": self.label,
            "kind": self.kind,
            "definitions": self.definitions,
        })
    }
}

fn section_text(section: Option<&Value>, key: &str) -> String {
    match section.and_then(|value| value.get(key)) {
        None | Some(Value::Null) | Some(Value::Bool(false)) => String::new(),
        Some(Value::Number(number)) if number.as_f64() == Some(0.0) => String::new(),
        Some(Value::String(text)) => text.trim().to_string(),
        Some(Value::Bool(true)) => "True".to_string(),
        Some(Value::Number(number)) => number.to_string(),
        Some(other) => other.to_string().trim().to_string(),
    }
}

fn home_dir() -> Option<String> {
    std::env::var("HOME")
        .ok()
        .filter(|value| !value.is_empty())
        .or_else(|| {
            std::env::var("USERPROFILE")
                .ok()
                .filter(|value| !value.is_empty())
        })
}

fn expand_user(text: &str) -> PathBuf {
    if text == "~" {
        if let Some(home) = home_dir() {
            return PathBuf::from(home);
        }
    } else if let Some(rest) = text.strip_prefix("~/").or_else(|| text.strip_prefix("~\\")) {
        if let Some(home) = home_dir() {
            return Path::new(&home).join(rest);
        }
    }
    PathBuf::from(text)
}

#[cfg(unix)]
fn is_executable(path: &Path) -> bool {
    use std::os::unix::fs::PermissionsExt;
    std::fs::metadata(path)
        .map(|metadata| metadata.is_file() && metadata.permissions().mode() & 0o111 != 0)
        .unwrap_or(false)
}

#[cfg(not(unix))]
fn is_executable(path: &Path) -> bool {
    std::fs::metadata(path)
        .map(|metadata| metadata.is_file())
        .unwrap_or(false)
}

/// `shutil.which` for one name, with the Windows `PATHEXT` suffix search.
pub(super) fn which(name: &str) -> Option<PathBuf> {
    if name.is_empty() {
        return None;
    }
    if name.contains('/') || name.contains('\\') {
        let direct = Path::new(name);
        return is_executable(direct).then(|| direct.to_path_buf());
    }
    let path = std::env::var_os("PATH")?;
    for entry in std::env::split_paths(&path) {
        let base = if entry.as_os_str().is_empty() {
            PathBuf::from(".")
        } else {
            entry
        };
        let candidate = base.join(name);
        if is_executable(&candidate) {
            return Some(candidate);
        }
        #[cfg(windows)]
        {
            let extensions =
                std::env::var("PATHEXT").unwrap_or_else(|_| ".COM;.EXE;.BAT;.CMD".to_string());
            for extension in extensions.split(';') {
                if extension.is_empty() {
                    continue;
                }
                let candidate = base.join(format!("{name}{extension}"));
                if is_executable(&candidate) {
                    return Some(candidate);
                }
            }
        }
    }
    None
}

/// The Java runtime the operator set, then `java` on `PATH`, then `JAVA_HOME`.
pub fn java_runtime() -> String {
    let override_value = std::env::var("ROMARCADE_JAVA").unwrap_or_default();
    let override_value = override_value.trim();
    if !override_value.is_empty() {
        return override_value.to_string();
    }
    if let Some(found) = which("java") {
        return found.to_string_lossy().to_string();
    }
    let home = std::env::var("JAVA_HOME").unwrap_or_default();
    let home = home.trim();
    if !home.is_empty() {
        for name in ["java", "java.exe"] {
            let candidate = Path::new(home).join("bin").join(name);
            if candidate.is_file() {
                return candidate.to_string_lossy().to_string();
            }
        }
    }
    String::new()
}

fn count_xml(directory: &Path) -> usize {
    let Ok(entries) = std::fs::read_dir(directory) else {
        return 0;
    };
    entries
        .filter_map(|entry| entry.ok())
        .filter(|entry| entry.file_name().to_string_lossy().ends_with(".xml"))
        .count()
}

/// The folder holding hi2txt's `<machine>.xml` files, under `db/` or the
/// root itself.
pub fn definitions_dir(root: &Path) -> String {
    for candidate in [root.join("db"), root.to_path_buf()] {
        let has_xml = std::fs::read_dir(&candidate)
            .map(|entries| {
                entries
                    .filter_map(|entry| entry.ok())
                    .any(|entry| entry.file_name().to_string_lossy().ends_with(".xml"))
            })
            .unwrap_or(false);
        if has_xml {
            return candidate.to_string_lossy().to_string();
        }
    }
    String::new()
}

fn with_hiscore_dat(decoder: Decoder, hiscore_dat: &str) -> Decoder {
    if hiscore_dat.is_empty() {
        return decoder;
    }
    Decoder {
        hiscore_dat: hiscore_dat.to_string(),
        ..decoder
    }
}

/// A decoder for a jar, an executable or a folder holding either.
pub fn decoder_from(path: &str, definitions: &str, java: &str) -> Option<Decoder> {
    if path.is_empty() {
        return None;
    }
    let target = expand_user(path);
    if target.is_dir() {
        for name in [
            "hi2txt.jar",
            "openhi2txt",
            "hi2txt",
            "hi2txt.exe",
            "openhi2txt.exe",
        ] {
            let candidate = target.join(name);
            if candidate.is_file() {
                return decoder_from(&candidate.to_string_lossy(), definitions, java);
            }
        }
        return None;
    }
    if !target.is_file() {
        return None;
    }
    let file_name = target
        .file_name()
        .map(|name| name.to_string_lossy().to_string())
        .unwrap_or_default();
    let is_jar = target
        .extension()
        .map(|ext| ext.to_string_lossy().eq_ignore_ascii_case("jar"))
        .unwrap_or(false);
    let parent = target.parent().unwrap_or_else(|| Path::new(""));
    let definitions = if definitions.is_empty() {
        definitions_dir(parent)
    } else {
        definitions.to_string()
    };
    if is_jar {
        let runtime = if java.is_empty() {
            java_runtime()
        } else {
            java.to_string()
        };
        if runtime.is_empty() {
            return None;
        }
        return Some(Decoder {
            command: vec![
                runtime,
                "-jar".to_string(),
                target.to_string_lossy().to_string(),
            ],
            definitions,
            hiscore_dat: String::new(),
            label: format!("hi2txt {file_name}"),
            kind: "hi2txt".to_string(),
        });
    }
    let kind = if file_name.to_lowercase().contains("openhi2txt") {
        "openhi2txt"
    } else {
        "hi2txt"
    };
    Some(Decoder {
        command: vec![target.to_string_lossy().to_string()],
        definitions,
        hiscore_dat: String::new(),
        label: format!("hi2txt ({file_name})"),
        kind: kind.to_string(),
    })
}

/// The hi2txt this machine will use: the operator's setting, then
/// `ROMARCADE_HI2TXT`, then `<data>/hi2txt`, then `PATH`.
pub fn find_decoder(section: Option<&Value>, data_root: &Path) -> Option<Decoder> {
    let definitions = section_text(section, "definitions");
    let java = section_text(section, "java");
    let hiscore_dat = section_text(section, "hiscore_dat");
    let env_path = std::env::var("ROMARCADE_HI2TXT").unwrap_or_default();
    let candidates = [
        section_text(section, "decoder"),
        env_path.trim().to_string(),
        data_root.join("hi2txt").to_string_lossy().to_string(),
    ];
    for path in &candidates {
        if path.is_empty() {
            continue;
        }
        if let Some(found) = decoder_from(path, &definitions, &java) {
            return Some(with_hiscore_dat(found, &hiscore_dat));
        }
    }
    for name in ["hi2txt", "openhi2txt", "hi2txt.exe", "openhi2txt.exe"] {
        let Some(found_path) = which(name) else {
            continue;
        };
        if let Some(found) = decoder_from(&found_path.to_string_lossy(), &definitions, &java) {
            return Some(with_hiscore_dat(found, &hiscore_dat));
        }
    }
    None
}

fn games_file(resource_dir: Option<&Path>) -> Option<PathBuf> {
    let mut candidates: Vec<PathBuf> = Vec::new();
    if let Some(directory) = resource_dir {
        candidates.push(directory.join("data").join("hi2txt-games.txt"));
        candidates.push(directory.join("hi2txt-games.txt"));
    }
    candidates.push(
        PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../rommarcade/data/hi2txt-games.txt"),
    );
    candidates.into_iter().find(|candidate| candidate.is_file())
}

/// Every machine hi2txt ships a definition for, as lower-case names, read
/// from the bundled list (so the answer needs no decoder installed).
pub fn supported_games(resource_dir: Option<&Path>) -> BTreeSet<String> {
    let mut names = BTreeSet::new();
    let Some(path) = games_file(resource_dir) else {
        return names;
    };
    let Ok(text) = std::fs::read_to_string(path) else {
        return names;
    };
    for line in text.lines() {
        let value = line.trim().to_lowercase();
        if !value.is_empty() && !value.starts_with('#') {
            names.insert(value);
        }
    }
    names
}

/// The MAME machine name of a game: its file name without the extension, which
/// the score files are named after.  Nothing when scores are switched off.
pub fn game_name(rom: &Value, config: &Value) -> String {
    if config.pointer("/highscores/enabled") == Some(&Value::Bool(false)) {
        return String::new();
    }
    let text = |value: &Value| value.as_str().unwrap_or("").trim().to_string();
    let files = rom["files"].as_array().into_iter().flatten();
    let files = files
        .filter(|file| matches!(text(&file["category"]).to_lowercase().as_str(), "" | "game"))
        .map(|file| text(&file["file_name"]));
    let named = ["target_name", "file_name", "fs_name"].map(|key| text(&rom[key]));
    let is_set_name = |stem: &str| {
        stem.len() <= 64
            && stem.starts_with(|c: char| c.is_ascii_alphanumeric())
            && stem
                .bytes()
                .all(|byte| byte.is_ascii_alphanumeric() || b"._-".contains(&byte))
    };
    files
        .chain(named)
        .map(|name| {
            let name = name.rsplit('/').next().unwrap_or("").to_string();
            let stem = name
                .rsplit_once('.')
                .map_or(name.as_str(), |(stem, _)| stem);
            stem.trim().to_lowercase()
        })
        .find(|stem| is_set_name(stem))
        .unwrap_or_default()
}

/// Whether hi2txt can read this machine's scores: by the installed tool's own
/// definitions, or by the bundled list when there is no tool.
pub fn is_supported(name: &str, config: &Value, resource_dir: Option<&Path>) -> bool {
    let section = config.get("highscores").filter(|value| value.is_object());
    match find_decoder(section, &crate::domain::paths::data_dir()) {
        Some(decoder) if !decoder.definitions.is_empty() => {
            let folder = Path::new(&decoder.definitions);
            [name.to_string(), name.to_uppercase()]
                .iter()
                .any(|name| folder.join(format!("{name}.xml")).is_file())
        }
        _ => supported_games(resource_dir).contains(name),
    }
}

/// `GET /api/highscores/status`: what this machine would decode with.
pub fn status_payload(config: &ConfigStore, resource_dir: Option<&Path>) -> Value {
    let current = config.get();
    let section = current.get("highscores").filter(|value| value.is_object());
    let enabled = !matches!(
        section.and_then(|value| value.get("enabled")),
        Some(Value::Bool(false))
    );
    let decoder = find_decoder(section, &crate::domain::paths::data_dir());
    let definitions_count = decoder
        .as_ref()
        .filter(|item| !item.definitions.is_empty())
        .map(|item| count_xml(Path::new(&item.definitions)))
        .unwrap_or(0);
    json!({
        "enabled": enabled,
        "decoder": decoder
            .as_ref()
            .map(Decoder::as_public)
            .unwrap_or_else(|| json!({"installed": false})),
        "command": decoder
            .as_ref()
            .map(|item| json!(item.command))
            .unwrap_or_else(|| json!([])),
        "definitions_count": definitions_count,
        "known_games": supported_games(resource_dir).len(),
        "java": java_runtime(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn temp_dir(name: &str) -> PathBuf {
        let path = std::env::temp_dir().join(format!(
            "rommarcade-highscores-{name}-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|duration| duration.as_nanos())
                .unwrap_or(0)
        ));
        std::fs::create_dir_all(&path).unwrap();
        path
    }

    #[test]
    fn jar_folders_read_their_db_and_java_override() {
        let dir = temp_dir("jar");
        let tools = dir.join("tools");
        std::fs::create_dir_all(tools.join("db")).unwrap();
        std::fs::write(tools.join("hi2txt.jar"), b"jar").unwrap();
        std::fs::write(tools.join("db").join("pacman.xml"), b"<xml/>").unwrap();
        std::fs::write(tools.join("db").join("galaga.xml"), b"<xml/>").unwrap();
        let java = dir.join("my-java");
        std::fs::write(&java, b"#!/bin/sh\n").unwrap();
        let java_text = java.to_string_lossy().to_string();
        let found = decoder_from(&tools.to_string_lossy(), "", &java_text).unwrap();
        assert_eq!(found.label, "hi2txt hi2txt.jar");
        assert_eq!(found.kind, "hi2txt");
        assert_eq!(
            found.command,
            vec![
                java_text.clone(),
                "-jar".to_string(),
                tools.join("hi2txt.jar").to_string_lossy().to_string()
            ]
        );
        assert_eq!(
            found.definitions,
            tools.join("db").to_string_lossy().to_string()
        );
        assert_eq!(found.hiscore_dat, "");
        assert_eq!(count_xml(Path::new(&found.definitions)), 2);

        let memory = dir.join("memory");
        std::fs::create_dir_all(memory.join("db")).unwrap();
        std::fs::write(memory.join("db").join("one.xml"), b"<xml/>").unwrap();
        std::fs::write(memory.join("two.xml"), b"<xml/>").unwrap();
        assert_eq!(
            definitions_dir(&memory),
            memory.join("db").to_string_lossy().to_string()
        );
    }

    #[test]
    fn executables_are_named_openhi2txt_or_hi2txt_with_their_parent_xml() {
        let dir = temp_dir("exe");
        let binary = dir.join("openhi2txt");
        std::fs::write(&binary, b"bin").unwrap();
        std::fs::write(dir.join("pacman.xml"), b"<xml/>").unwrap();
        let found = decoder_from(&binary.to_string_lossy(), "", "").unwrap();
        assert_eq!(found.label, "hi2txt (openhi2txt)");
        assert_eq!(found.kind, "openhi2txt");
        assert_eq!(found.command, vec![binary.to_string_lossy().to_string()]);
        assert_eq!(found.definitions, dir.to_string_lossy().to_string());

        let missing = decoder_from(&dir.join("nope").to_string_lossy(), "", "");
        assert!(missing.is_none());
        assert!(decoder_from("", "", "").is_none());
    }

    #[test]
    fn find_decoder_prefers_the_operator_setting_and_applies_hiscore_dat() {
        let dir = temp_dir("find");
        let tools = dir.join("tools");
        std::fs::create_dir_all(&tools).unwrap();
        let binary = tools.join("hi2txt");
        std::fs::write(&binary, b"bin").unwrap();
        let java = dir.join("java");
        std::fs::write(&java, b"java").unwrap();
        let section = json!({
            "decoder": tools.to_string_lossy(),
            "java": java.to_string_lossy(),
            "hiscore_dat": "/tmp/hi.dat",
        });
        let found = find_decoder(Some(&section), &dir.join("data")).unwrap();
        assert_eq!(found.kind, "hi2txt");
        assert_eq!(found.hiscore_dat, "/tmp/hi.dat");
        assert_eq!(found.definitions, "");
        assert_eq!(
            expand_user("/absolute/path"),
            PathBuf::from("/absolute/path")
        );
    }

    #[test]
    fn status_reports_the_decoder_the_definitions_and_the_bundled_games() {
        let dir = temp_dir("status");
        let tools = dir.join("hi2txt");
        std::fs::create_dir_all(tools.join("db")).unwrap();
        std::fs::write(tools.join("hi2txt.jar"), b"jar").unwrap();
        std::fs::write(tools.join("db").join("a.xml"), b"<xml/>").unwrap();
        std::fs::write(tools.join("db").join("b.xml"), b"<xml/>").unwrap();
        let java = dir.join("java");
        std::fs::write(&java, b"java").unwrap();
        let store = ConfigStore::new(Some(dir.join("config.json")));
        store
            .update(&json!({"highscores": {
                "decoder": tools.to_string_lossy(),
                "java": java.to_string_lossy(),
            }}))
            .unwrap();
        let data = status_payload(&store, None);
        assert_eq!(data["enabled"], json!(true));
        assert_eq!(data["decoder"]["installed"], json!(true));
        assert_eq!(data["decoder"]["label"], json!("hi2txt hi2txt.jar"));
        assert_eq!(data["decoder"]["kind"], json!("hi2txt"));
        assert_eq!(
            data["command"][0],
            json!(java.to_string_lossy().to_string())
        );
        assert_eq!(data["definitions_count"], json!(2));
        assert!(data["known_games"].as_u64().unwrap() >= 2000);
        assert!(data["java"].is_string());

        store
            .update(&json!({"highscores": {"enabled": false}}))
            .unwrap();
        let disabled = status_payload(&store, None);
        assert_eq!(disabled["enabled"], json!(false));
    }
}
