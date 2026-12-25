//! Big Picture themes: folders a person drops into `themes/` in the data
//! directory, each with a `theme.json` and the pictures, fonts and CSS it names.
//!
//! The page owns what a theme means (`frontend/src/kiosk/theme.ts`).  This half
//! lists the folders and serves their files, and only the kinds of file a theme
//! can use: a theme changes how Big Picture looks, and never runs code.

use std::path::{Path, PathBuf};

use serde_json::{json, Value};

const MANIFEST: &str = "theme.json";
const MANIFEST_LIMIT: u64 = 256 * 1024;
pub const FILE_LIMIT: u64 = 32 * 1024 * 1024;
const FILES_MAX: usize = 4000;
const DEPTH_MAX: usize = 4;

pub fn is_id(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= 64
        && name.starts_with(|ch: char| ch.is_ascii_alphanumeric())
        && name
            .bytes()
            .all(|byte| byte.is_ascii_alphanumeric() || b"._-".contains(&byte))
}

/// What a file is served as; `None` for one a theme has no use for.
pub fn kind(path: &str) -> Option<&'static str> {
    let (_, extension) = path.rsplit_once('.')?;
    Some(match extension.to_ascii_lowercase().as_str() {
        "css" => "text/css; charset=utf-8",
        "png" => "image/png",
        "jpg" | "jpeg" => "image/jpeg",
        "webp" => "image/webp",
        "avif" => "image/avif",
        "gif" => "image/gif",
        "svg" => "image/svg+xml",
        "woff2" => "font/woff2",
        "woff" => "font/woff",
        "ttf" => "font/ttf",
        "otf" => "font/otf",
        _ => return None,
    })
}

fn collect(folder: &Path, prefix: &str, depth: usize, out: &mut Vec<String>) {
    let Ok(entries) = std::fs::read_dir(folder) else {
        return;
    };
    for entry in entries.flatten() {
        if out.len() >= FILES_MAX {
            return;
        }
        let Ok(name) = entry.file_name().into_string() else {
            continue;
        };
        if name.starts_with('.') {
            continue;
        }
        let path = format!("{prefix}{name}");
        // Links are not followed here; `file` checks where one leads.
        match entry.file_type() {
            Ok(found) if found.is_dir() && depth < DEPTH_MAX => {
                collect(&entry.path(), &format!("{path}/"), depth + 1, out);
            }
            Ok(found) if found.is_file() && kind(&name).is_some() => out.push(path),
            _ => {}
        }
    }
}

pub fn manifest(folder: &Path) -> Result<Value, String> {
    let path = folder.join(MANIFEST);
    let size = std::fs::metadata(&path)
        .map_err(|_| format!("There is no {MANIFEST} in this folder."))?
        .len();
    if size > MANIFEST_LIMIT {
        return Err(format!("{MANIFEST} is larger than 256 KB."));
    }
    let text = std::fs::read_to_string(&path)
        .map_err(|error| format!("{MANIFEST} can't be read: {error}"))?;
    match serde_json::from_str::<Value>(text.trim_start_matches('\u{feff}')) {
        Ok(value) if value.is_object() => Ok(value),
        Ok(_) => Err(format!("{MANIFEST} has to hold one object, in braces.")),
        Err(error) => Err(format!("{MANIFEST} isn't valid JSON: {error}")),
    }
}

/// `GET /api/themes`: every folder, a broken one with its reason.
pub fn list(root: &Path) -> Value {
    // Made here, so that the folder the settings name is there to open.
    let _ = std::fs::create_dir_all(root);
    let mut names: Vec<String> = std::fs::read_dir(root)
        .into_iter()
        .flatten()
        .flatten()
        .filter(|entry| entry.path().is_dir())
        .filter_map(|entry| entry.file_name().into_string().ok())
        .filter(|name| is_id(name))
        .collect();
    names.sort_by_key(|name| name.to_lowercase());
    let themes: Vec<Value> = names
        .into_iter()
        .map(|id| {
            let folder = root.join(&id);
            match manifest(&folder) {
                Ok(manifest) => {
                    let mut files = Vec::new();
                    collect(&folder, "", 0, &mut files);
                    files.sort();
                    json!({"id": id, "manifest": manifest, "files": files, "error": "",
                        "store": super::theme_store::is_from_store(&folder)})
                }
                Err(error) => json!({"id": id, "manifest": {}, "files": [], "error": error,
                    "store": super::theme_store::is_from_store(&folder)}),
            }
        })
        .collect();
    json!({"folder": root.to_string_lossy(), "themes": themes})
}

/// A path inside a theme, of a file a theme can use.
pub fn is_file_name(name: &str) -> bool {
    let plain = |part: &str| !part.is_empty() && !part.starts_with('.') && !part.contains(':');
    kind(name).is_some() && !name.contains('\\') && name.split('/').all(plain)
}

/// One file of a theme and what it is; `None` for anything outside the theme.
pub fn file(root: &Path, id: &str, name: &str) -> Option<(PathBuf, &'static str)> {
    let kind = kind(name)?;
    if !is_id(id) || !is_file_name(name) {
        return None;
    }
    let folder = root.join(id).canonicalize().ok()?;
    let path = folder.join(name).canonicalize().ok()?;
    let size = std::fs::metadata(&path)
        .ok()
        .filter(|meta| meta.is_file())?;
    (path.starts_with(&folder) && size.len() <= FILE_LIMIT).then_some((path, kind))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::commands::core::tests::temp_dir;

    fn put(root: &Path, name: &str, text: &str) {
        let path = root.join(name);
        std::fs::create_dir_all(path.parent().unwrap()).unwrap();
        std::fs::write(path, text).unwrap();
    }

    #[test]
    fn themes_are_listed_with_their_files_and_a_broken_one_says_why() {
        let root = temp_dir("themes").join("themes");
        assert_eq!(list(&root)["themes"], json!([]));
        assert!(root.is_dir(), "the folder is there to put a theme in");
        put(&root, "night/theme.json", "\u{feff}{\"name\": \"Night\"}");
        put(&root, "night/platforms/snes.svg", "<svg/>");
        put(&root, "night/run.js", "alert(1)");
        put(&root, "night/.git/x.png", "");
        put(&root, "Broken/theme.json", "{\"name\": ");
        put(&root, "empty/art.png", "");
        put(&root, "a list/theme.json", "[]");
        let answer = list(&root);
        let themes = answer["themes"].as_array().unwrap();
        let ids: Vec<_> = themes.iter().map(|theme| theme["id"].clone()).collect();
        assert_eq!(ids, ["Broken", "empty", "night"]);
        assert!(themes[0]["error"].as_str().unwrap().contains("valid JSON"));
        assert!(themes[1]["error"]
            .as_str()
            .unwrap()
            .contains("no theme.json"));
        assert_eq!(themes[2]["manifest"]["name"], "Night");
        assert_eq!(themes[2]["files"], json!(["platforms/snes.svg"]));
        assert_eq!(answer["folder"], json!(root.to_string_lossy()));
    }

    #[test]
    fn only_a_themes_own_pictures_fonts_and_css_are_served() {
        let base = temp_dir("theme-files");
        let root = base.join("themes");
        put(&base, "secret.png", "secret");
        put(&root, "night/theme.css", "a{}");
        put(&root, "night/fonts/A b.woff2", "font");
        put(&root, "night/theme.json", "{}");
        put(&root, "night/run.js", "");
        put(&root, "night/page.html", "");
        put(&root, "other/x.png", "");
        assert_eq!(
            file(&root, "night", "theme.css").unwrap().1,
            "text/css; charset=utf-8"
        );
        assert_eq!(
            file(&root, "night", "fonts/A b.woff2").unwrap().1,
            "font/woff2"
        );
        for name in [
            "theme.json",
            "run.js",
            "page.html",
            "gone.png",
            "",
            "../other/x.png",
            "../../secret.png",
            "/etc/x.png",
            "fonts//x.png",
            "..\\x.png",
            "C:x.png",
        ] {
            assert!(file(&root, "night", name).is_none(), "{name}");
        }
        assert!(file(&root, "..", "secret.png").is_none());
        #[cfg(unix)]
        {
            std::os::unix::fs::symlink(base.join("secret.png"), root.join("night/link.png"))
                .unwrap();
            assert!(file(&root, "night", "link.png").is_none());
        }
    }
}
