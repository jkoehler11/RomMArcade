//! What the page remembers: pinned games, sorts, the music queue.
//!
//! A webview keeps a page's storage by address, port included, so whenever the
//! app's own server moved to another port the page started with none of it.
//! The page still reads its storage, but this file is what lasts: every page is
//! served with the file's content in it (`put_in`) and sends each change back
//! (`frontend/src/lib/kept.ts`).

use std::io;
use std::path::{Path, PathBuf};
use std::sync::{Mutex, PoisonError};

use serde_json::{Map, Value};

use super::{paths, saves::write_atomic};

/// Every key the page keeps starts with this.
pub const PREFIX: &str = "rommarcade";

pub fn path() -> PathBuf {
    paths::data_dir().join("page-settings.json")
}

/// Key to stored text; `None` while nothing was ever saved.
pub fn read(path: &Path) -> Option<Map<String, Value>> {
    let text = std::fs::read_to_string(path).ok()?;
    match serde_json::from_str(&text) {
        Ok(Value::Object(kept)) => Some(kept),
        _ => None,
    }
}

/// Text sets a key and null forgets it.  Anything else is not the page's.
pub fn save(path: &Path, changes: &Map<String, Value>) -> io::Result<()> {
    static ONE_AT_A_TIME: Mutex<()> = Mutex::new(());
    let _guard = ONE_AT_A_TIME.lock().unwrap_or_else(PoisonError::into_inner);
    let mut kept = read(path).unwrap_or_default();
    for (key, value) in changes.iter().filter(|(key, _)| key.starts_with(PREFIX)) {
        match value {
            Value::String(_) => drop(kept.insert(key.clone(), value.clone())),
            Value::Null => drop(kept.remove(key)),
            _ => {}
        }
    }
    let mut text = serde_json::to_vec_pretty(&kept)?;
    text.push(b'\n');
    write_atomic(path, &text)
}

/// The page with what was kept in its head, where it is read before anything
/// is drawn.  `null` tells the page there is no file yet.
pub fn put_in(page: Vec<u8>, kept: Option<Map<String, Value>>) -> Vec<u8> {
    let page = match String::from_utf8(page) {
        Ok(page) => page,
        Err(error) => return error.into_bytes(),
    };
    // A game's name must not be able to close the script element.
    let kept = Value::from(kept).to_string().replace('<', "\\u003c");
    let script = format!("<script type=\"application/json\" id=\"kept\">{kept}</script></head>");
    page.replacen("</head>", &script, 1).into_bytes()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::commands::core::tests::temp_dir;
    use serde_json::json;

    fn changes(value: Value) -> Map<String, Value> {
        value.as_object().unwrap().clone()
    }

    #[test]
    fn changes_are_added_to_what_was_kept() {
        let path = temp_dir("page-settings").join("page-settings.json");
        assert_eq!(read(&path), None);
        save(
            &path,
            &changes(json!({"rommarcade.pinned": "[1]", "rommarcade.sort": "{}"})),
        )
        .unwrap();
        save(
            &path,
            &changes(json!({"rommarcade.sort": null, "rommarcade:x": "a", "other": "b", "rommarcade.n": 4})),
        )
        .unwrap();
        assert_eq!(
            Value::from(read(&path)),
            json!({"rommarcade.pinned": "[1]", "rommarcade:x": "a"})
        );
        // A file nobody can read is as good as none, and the next save mends it.
        std::fs::write(&path, "{\"rommarcade").unwrap();
        assert_eq!(read(&path), None);
        save(&path, &changes(json!({"rommarcade.sort": "{}"}))).unwrap();
        assert_eq!(Value::from(read(&path)), json!({"rommarcade.sort": "{}"}));
    }

    #[test]
    fn the_page_carries_what_was_kept_and_a_name_cannot_end_the_script() {
        let page = b"<html><head><title>x</title></head><body></body></html>".to_vec();
        let empty = String::from_utf8(put_in(page.clone(), None)).unwrap();
        assert!(
            empty.contains("id=\"kept\">null</script></head>"),
            "{empty}"
        );
        let kept = changes(json!({"rommarcade.pinned": "</script><b>"}));
        let full = String::from_utf8(put_in(page, Some(kept))).unwrap();
        assert_eq!(full.matches("</script>").count(), 1, "{full}");
        let script = full.split("id=\"kept\">").nth(1).unwrap();
        let script = script.split("</script>").next().unwrap();
        assert_eq!(
            serde_json::from_str::<Value>(script).unwrap(),
            json!({"rommarcade.pinned": "</script><b>"})
        );
    }
}
