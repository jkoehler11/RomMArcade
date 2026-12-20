//! One game's high scores: finding the file MAME wrote and reading it with
//! hi2txt.  Which hi2txt this machine has is `domain/highscores.rs`.

use std::collections::BTreeSet;
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime};

use serde_json::{json, Value};

use super::highscores::Decoder;
use super::program;

/// What MAME calls a machine's own memory, and so what hi2txt looks for.
const MEMORY_NAMES: [&str; 7] = [
    "nvram", "eeprom", "earom", "saveram", "sram", "game", "backup1",
];
const MAX_FILE: u64 = 4 * 1024 * 1024;
const MAX_FOLDERS: usize = 64;
const TIMEOUT: Duration = Duration::from_secs(30);

/// Every file in one folder that could hold this machine's scores.
fn machine_files(folder: &Path, name: &str, out: &mut BTreeSet<PathBuf>) {
    let endings = ["hi", "nv", "ram", "hi2"];
    out.extend(endings.map(|end| folder.join(format!("{name}.{end}"))));
    let entries = std::fs::read_dir(folder.join(name)).into_iter().flatten();
    out.extend(entries.flatten().map(|entry| entry.path()));
}

/// The newest score file for a machine.  MAME keeps `nvram/` and `hi/` right
/// below its folder; RetroArch has one folder per core.
pub fn find_file(name: &str, roots: &[PathBuf]) -> Option<PathBuf> {
    if name.is_empty() {
        return None;
    }
    let mut found = BTreeSet::new();
    for root in roots {
        let entries = std::fs::read_dir(root).into_iter().flatten().flatten();
        let mut folders: Vec<_> = entries
            .map(|entry| entry.path())
            .filter(|path| path.is_dir())
            .collect();
        folders.sort();
        folders.truncate(MAX_FOLDERS);
        folders.insert(0, root.clone());
        for folder in folders {
            machine_files(&folder, name, &mut found);
            machine_files(&folder.join("nvram"), name, &mut found);
            let hi = folder.join("hi");
            found.insert(hi.join(format!("{name}.hi")));
            found.insert(hi.join(name).join(format!("{name}.hi")));
        }
    }
    let dated = found.into_iter().filter_map(|path| {
        let meta = path.metadata().ok()?;
        let at = meta.modified().unwrap_or(SystemTime::UNIX_EPOCH);
        (meta.is_file() && meta.len() <= MAX_FILE).then_some((at, path))
    });
    dated.max().map(|(_, path)| path)
}

#[derive(Default)]
pub struct Scores {
    pub tables: Vec<Value>,
    pub fields: Vec<Value>,
    pub error: String,
}

fn first_line(text: &str) -> String {
    let mut lines = text.lines().map(str::trim);
    let line = lines.find(|line| !line.is_empty() && !line.starts_with('<'));
    line.unwrap_or("").chars().take(300).collect()
}

/// Read hi2txt's `-xml` answer.  Its complaints come before the document.
fn parse(text: &str) -> Scores {
    let failed = |error: String| Scores {
        error,
        ..Scores::default()
    };
    let Some(start) = text.find("<hi2txt") else {
        return failed(first_line(text));
    };
    let Ok(document) = roxmltree::Document::parse(text[start..].trim_end()) else {
        return failed("hi2txt printed a broken document.".into());
    };
    let children = |node: roxmltree::Node, name: &str| -> Vec<String> {
        node.children()
            .filter(|child| child.has_tag_name(name))
            .map(|child| child.text().unwrap_or("").trim().to_string())
            .collect()
    };
    let mut scores = Scores::default();
    for node in document.root_element().children() {
        let id = node.attribute("id").unwrap_or("").trim();
        if node.has_tag_name("table") {
            let columns = children(node, "col");
            let rows = node.children().filter(|child| child.has_tag_name("row"));
            let rows: Vec<_> = rows
                .map(|row| children(row, "cell"))
                .filter(|cells| !cells.is_empty())
                .collect();
            if !columns.is_empty() && !rows.is_empty() {
                scores
                    .tables
                    .push(json!({"id": id, "columns": columns, "rows": rows}));
            }
        } else if node.has_tag_name("field") && !id.is_empty() {
            let value = node.text().unwrap_or("").trim();
            scores.fields.push(json!({"id": id, "value": value}));
        }
    }
    if scores.tables.is_empty() && scores.fields.is_empty() {
        scores.error = first_line(&text[..start]);
    }
    scores
}

fn run(decoder: &Decoder, file: &Path) -> Scores {
    let mut argv: Vec<&str> = decoder.command.iter().map(String::as_str).collect();
    if !decoder.definitions.is_empty() {
        argv.extend(["-descr", &decoder.definitions]);
    }
    if !decoder.hiscore_dat.is_empty() {
        argv.extend(["-hiscoredat", &decoder.hiscore_dat]);
    }
    let file = file.to_string_lossy();
    argv.extend(["-r", "-xml", &file]);
    let ran = program::run(&argv, TIMEOUT);
    let mut scores = parse(&ran.out);
    if scores.tables.is_empty() && scores.error.is_empty() {
        scores.error = first_line(&ran.err);
        if scores.error.is_empty() {
            scores.error = "hi2txt read no score table.".into();
        }
    }
    scores
}

/// The file names hi2txt's own description of this machine asks for.
fn wanted_names(decoder: &Decoder, name: &str) -> Vec<String> {
    let path = Path::new(&decoder.definitions).join(format!("{name}.xml"));
    let text = std::fs::read_to_string(path).unwrap_or_default();
    let options = roxmltree::ParsingOptions {
        allow_dtd: true,
        ..Default::default()
    };
    let mut names = Vec::new();
    if let Ok(document) = roxmltree::Document::parse_with_options(&text, options) {
        let nodes = document.descendants();
        names.extend(
            nodes
                .filter(|node| node.has_tag_name("structure"))
                .filter_map(|node| node.attribute("file"))
                .map(|file| file.trim().to_string()),
        );
    }
    names.extend(MEMORY_NAMES.map(String::from));
    let mut seen = BTreeSet::new();
    names.retain(|name| {
        let plain = !name.is_empty() && !name.contains(['/', '\\']) && name != "..";
        plain && seen.insert(name.clone())
    });
    names
}

/// Decode a score file where it is.  Only when that reads nothing is a copy
/// tried under each name hi2txt expects; the player's own file never changes.
pub fn decode(decoder: &Decoder, file: &Path, name: &str) -> Scores {
    let first = run(decoder, file);
    let own = file.file_name().unwrap_or_default().to_string_lossy();
    if !first.tables.is_empty()
        || own.to_lowercase().ends_with(".hi")
        || MEMORY_NAMES.contains(&own.as_ref())
    {
        return first;
    }
    let folder = std::env::temp_dir().join(format!(
        "rommarcade-hi2txt-{}",
        uuid::Uuid::new_v4().simple()
    ));
    let mut found = None;
    if std::fs::create_dir(&folder).is_ok() {
        for wanted in wanted_names(decoder, name) {
            let copy = folder.join(wanted);
            if std::fs::copy(file, &copy).is_err() {
                break;
            }
            let scores = run(decoder, &copy);
            if !scores.tables.is_empty() {
                found = Some(scores);
                break;
            }
        }
        let _ = std::fs::remove_dir_all(&folder);
    }
    found.unwrap_or(first)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn temp() -> PathBuf {
        let dir = std::env::temp_dir().join(format!("rommarcade-scores-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn write(path: &Path, text: &str) {
        std::fs::create_dir_all(path.parent().unwrap()).unwrap();
        std::fs::write(path, text).unwrap();
    }

    #[test]
    fn the_newest_file_of_either_layout_is_found() {
        let dir = temp();
        assert!(find_file("pacman", std::slice::from_ref(&dir)).is_none());
        let old = dir.join("nvram/pacman/eeprom");
        write(&old, "x");
        let at = SystemTime::now() - Duration::from_secs(600);
        let file = std::fs::File::options().write(true).open(&old).unwrap();
        file.set_modified(at).unwrap();
        assert_eq!(find_file("pacman", std::slice::from_ref(&dir)), Some(old));
        let new = dir.join("fbneo/pacman.hi");
        write(&new, "x");
        write(&dir.join("fbneo/pacmania.hi"), "x");
        assert_eq!(find_file("pacman", std::slice::from_ref(&dir)), Some(new));
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn tables_fields_and_complaints_are_read() {
        let scores = parse(
            "note\n<hi2txt><table id='t'><col>RANK</col><col>SCORE</col>\
             <row><cell>1</cell><cell> 900 </cell></row><row/></table>\
             <field id='TOP'>900</field><field>x</field></hi2txt>\n",
        );
        assert_eq!(
            scores.tables,
            [json!({"id": "t", "columns": ["RANK", "SCORE"], "rows": [["1", "900"]]})]
        );
        assert_eq!(scores.fields, [json!({"id": "TOP", "value": "900"})]);
        assert_eq!(scores.error, "");
        assert_eq!(parse("\nno structure\n<hi2txt/>").error, "no structure");
        assert_eq!(parse("boom").error, "boom");
        assert!(parse("<hi2txt><table>").error.contains("broken"));
    }

    #[cfg(unix)]
    #[test]
    fn a_renamed_copy_is_tried_and_the_original_is_left_alone() {
        use std::os::unix::fs::PermissionsExt;
        let dir = temp();
        let tool = dir.join("hi2txt");
        write(
            &tool,
            "#!/bin/sh\nfor last; do :; done\n\
             [ \"$(basename \"$last\")\" = odd.bin ] || { echo none; exit 1; }\n\
             echo '<hi2txt><table><col>A</col><row><cell>1</cell></row></table></hi2txt>'\n",
        );
        std::fs::set_permissions(&tool, std::fs::Permissions::from_mode(0o755)).unwrap();
        write(
            &dir.join("db/game.xml"),
            "<!DOCTYPE hi2txt><hi2txt><structure file='odd.bin'/></hi2txt>",
        );
        let decoder = Decoder {
            command: vec![tool.to_string_lossy().into()],
            definitions: dir.join("db").to_string_lossy().into(),
            hiscore_dat: String::new(),
            label: String::new(),
            kind: String::new(),
        };
        let file = dir.join("game.nv");
        write(&file, "x");
        assert_eq!(decode(&decoder, &file, "game").tables.len(), 1);
        assert!(file.is_file());
        write(&dir.join("game.hi"), "x");
        assert_eq!(decode(&decoder, &dir.join("game.hi"), "game").error, "none");
        std::fs::remove_dir_all(dir).unwrap();
    }
}
