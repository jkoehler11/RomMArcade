//! Settings the page left behind at its earlier addresses, on Linux.
//!
//! WebKitGTK keeps one SQLite file per address (`http_127.0.0.1_<port>`), and
//! the app used to be at a new port after every launch, and later after any
//! launch that found its port taken.  The first start that keeps settings in a
//! file (`page_settings`) takes over the last address's settings, and the
//! games pinned at any of them.

use std::ffi::{c_char, c_int, c_void, CStr, CString};
use std::os::unix::ffi::OsStrExt;
use std::path::{Path, PathBuf};
use std::ptr::{null, null_mut};
use std::time::SystemTime;

use libloading::Library;
use serde_json::{Map, Value};

use super::page_settings;

const PINNED: &str = "rommarcade.pinned";
const ROW: c_int = 100;
const READ_WRITE: c_int = 2;

/// Fill `settings` from the files in `folder`, unless it is there already.
pub fn import(folder: &Path, settings: &Path) {
    if settings.exists() {
        return;
    }
    let files = by_age(folder);
    if files.is_empty() {
        return;
    }
    let work = settings.with_extension("import");
    let kept = read_all(&files, &work);
    let _ = std::fs::remove_dir_all(&work);
    match kept.map(|kept| merge(&kept)) {
        Ok(kept) if kept.is_empty() => {}
        Ok(kept) => match page_settings::save(settings, &kept) {
            Ok(()) => println!(
                "rommarcade: took over the page's settings from {} earlier addresses",
                files.len()
            ),
            Err(error) => println!("rommarcade: the page's settings were not kept: {error}"),
        },
        Err(error) => println!("rommarcade: the page's earlier settings were not read: {error}"),
    }
}

/// The storage files, the one used last at the end.
fn by_age(folder: &Path) -> Vec<PathBuf> {
    let changed = |path: &Path| path.metadata().and_then(|meta| meta.modified()).ok();
    let mut files: Vec<(Option<SystemTime>, PathBuf)> = std::fs::read_dir(folder)
        .into_iter()
        .flatten()
        .flatten()
        .map(|entry| entry.path())
        .filter(|path| path.extension().is_some_and(|kind| kind == "localstorage"))
        .map(|path| (changed(&path).max(changed(&log_of(&path))), path))
        .collect();
    files.sort();
    files.into_iter().map(|(_, path)| path).collect()
}

/// SQLite's write-ahead log: what was written last may only be there.
fn log_of(path: &Path) -> PathBuf {
    let mut name = path.as_os_str().to_owned();
    name.push("-wal");
    PathBuf::from(name)
}

fn read_all(files: &[PathBuf], work: &Path) -> Result<Vec<Map<String, Value>>, String> {
    let sqlite = Sqlite::load().map_err(|error| error.to_string())?;
    std::fs::create_dir_all(work).map_err(|error| error.to_string())?;
    let copy = work.join("page.localstorage");
    let mut out = Vec::new();
    for file in files {
        // A copy, because reading a log writes beside it.
        let _ = std::fs::remove_file(log_of(&copy));
        let _ = std::fs::copy(log_of(file), log_of(&copy));
        if std::fs::copy(file, &copy).is_ok() {
            // One damaged file does not cost the others.
            out.extend(sqlite.items(&copy));
        }
    }
    Ok(out)
}

/// The last address's settings, with every address's pins, oldest first.
fn merge(all: &[Map<String, Value>]) -> Map<String, Value> {
    let mut pins: Vec<Value> = Vec::new();
    for kept in all {
        let text = kept.get(PINNED).and_then(Value::as_str).unwrap_or("");
        let games: Vec<Value> = serde_json::from_str(text).unwrap_or_default();
        for game in games.into_iter().filter(|game| game["id"].is_u64()) {
            match pins.iter_mut().find(|pin| pin["id"] == game["id"]) {
                Some(pin) => *pin = game,
                None => pins.push(game),
            }
        }
    }
    let mut out = all.last().cloned().unwrap_or_default();
    if !pins.is_empty() {
        out.insert(PINNED.into(), Value::from(pins).to_string().into());
    }
    out
}

/// The few calls this needs of the SQLite that WebKitGTK already loads.
struct Sqlite(Library);

type Open = unsafe extern "C" fn(*const c_char, *mut *mut c_void, c_int, *const c_char) -> c_int;
type Prepare = unsafe extern "C" fn(
    *mut c_void,
    *const c_char,
    c_int,
    *mut *mut c_void,
    *mut *const c_char,
) -> c_int;
type OfHandle = unsafe extern "C" fn(*mut c_void) -> c_int;
type Text = unsafe extern "C" fn(*mut c_void, c_int) -> *const c_char;
type Blob = unsafe extern "C" fn(*mut c_void, c_int) -> *const u8;
type Size = unsafe extern "C" fn(*mut c_void, c_int) -> c_int;

impl Sqlite {
    fn load() -> Result<Self, libloading::Error> {
        // SAFETY: SQLite's initialisers have no preconditions.
        unsafe { Library::new("libsqlite3.so.0") }.map(Sqlite)
    }

    /// The page's own keys in one storage file.
    fn items(&self, path: &Path) -> Option<Map<String, Value>> {
        let name = CString::new(path.as_os_str().as_bytes()).ok()?;
        // SAFETY: the types above are the ones in sqlite3.h; every handle is
        // closed before this returns, and column data is copied before the
        // next step.
        unsafe {
            let open = self.0.get::<Open>(c"sqlite3_open_v2").ok()?;
            let prepare = self.0.get::<Prepare>(c"sqlite3_prepare_v2").ok()?;
            let step = self.0.get::<OfHandle>(c"sqlite3_step").ok()?;
            let text = self.0.get::<Text>(c"sqlite3_column_text").ok()?;
            let blob = self.0.get::<Blob>(c"sqlite3_column_blob").ok()?;
            let size = self.0.get::<Size>(c"sqlite3_column_bytes").ok()?;
            let finalize = self.0.get::<OfHandle>(c"sqlite3_finalize").ok()?;
            let close = self.0.get::<OfHandle>(c"sqlite3_close").ok()?;

            let mut db = null_mut();
            let mut rows = null_mut();
            let sql = c"SELECT key, value FROM ItemTable";
            let ready = open(name.as_ptr(), &mut db, READ_WRITE, null()) == 0
                && prepare(db, sql.as_ptr(), -1, &mut rows, null_mut()) == 0;
            let mut out = Map::new();
            while ready && step(rows) == ROW {
                let (key, value) = (text(rows, 0), blob(rows, 1));
                if key.is_null() || value.is_null() {
                    continue;
                }
                let key = CStr::from_ptr(key).to_string_lossy().into_owned();
                let bytes = std::slice::from_raw_parts(value, size(rows, 1).max(0) as usize);
                if key.starts_with(page_settings::PREFIX) {
                    out.insert(key, utf16(bytes).into());
                }
            }
            finalize(rows);
            close(db);
            ready.then_some(out)
        }
    }
}

/// WebKit stores a value as the UTF-16 it has in memory.
fn utf16(bytes: &[u8]) -> String {
    let units: Vec<u16> = bytes
        .as_chunks()
        .0
        .iter()
        .map(|pair| u16::from_ne_bytes(*pair))
        .collect();
    String::from_utf16_lossy(&units)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::commands::core::tests::temp_dir;
    use serde_json::json;
    use std::time::Duration;

    type Exec = unsafe extern "C" fn(
        *mut c_void,
        *const c_char,
        *const c_void,
        *mut c_void,
        *mut c_void,
    ) -> c_int;

    /// A storage file as WebKitGTK writes it, last used `age` seconds ago.
    fn storage(folder: &Path, port: u16, age: u64, items: &[(&str, &str)]) {
        let path = folder.join(format!("http_127.0.0.1_{port}.localstorage"));
        let mut sql = "PRAGMA journal_mode=WAL; CREATE TABLE ItemTable \
                       (key TEXT UNIQUE ON CONFLICT REPLACE, value BLOB NOT NULL);"
            .to_string();
        for (key, value) in items {
            let hex: String = value
                .encode_utf16()
                .flat_map(u16::to_ne_bytes)
                .map(|byte| format!("{byte:02x}"))
                .collect();
            sql += &format!("INSERT INTO ItemTable VALUES ('{key}', X'{hex}');");
        }
        let sqlite = Sqlite::load().unwrap();
        let (name, sql) = (
            CString::new(path.as_os_str().as_bytes()).unwrap(),
            CString::new(sql).unwrap(),
        );
        unsafe {
            let mut db = null_mut();
            let open = sqlite.0.get::<Open>(c"sqlite3_open_v2").unwrap();
            assert_eq!(open(name.as_ptr(), &mut db, READ_WRITE | 4, null()), 0);
            let exec = sqlite.0.get::<Exec>(c"sqlite3_exec").unwrap();
            assert_eq!(exec(db, sql.as_ptr(), null(), null_mut(), null_mut()), 0);
            // Copied while it is open, as a killed app leaves it: the rows are
            // still in the log.
            let (left, log) = (path.with_extension("left"), log_of(&path));
            std::fs::copy(&path, &left).unwrap();
            let rows = std::fs::read(&log).unwrap();
            sqlite.0.get::<OfHandle>(c"sqlite3_close").unwrap()(db);
            std::fs::rename(&left, &path).unwrap();
            std::fs::write(&log, rows).unwrap();
        }
        let when = SystemTime::now() - Duration::from_secs(age);
        for file in [log_of(&path), path] {
            let file = std::fs::File::options().write(true).open(file).unwrap();
            file.set_modified(when).unwrap();
        }
    }

    #[test]
    fn the_last_address_and_every_pin_are_taken_over_once() {
        let folder = temp_dir("old-storage");
        let settings = folder.join("page-settings.json");
        import(&folder, &settings);
        assert!(!settings.exists(), "nothing to take over");

        let pin = |id: u64, name: &str| json!({"id": id, "name": name});
        let pins = |all: &[Value]| Value::from(all).to_string();
        storage(
            &folder,
            40001,
            300,
            &[
                (PINNED, &pins(&[pin(1, "Pokémon"), pin(2, "old name")])),
                ("rommarcade.sort", "old"),
                ("rommarcade.gone", "old"),
            ],
        );
        storage(
            &folder,
            40002,
            200,
            &[(PINNED, &pins(&[pin(2, "Crazy Taxi")]))],
        );
        storage(
            &folder,
            40003,
            100,
            &[(PINNED, "[]"), ("rommarcade.sort", "new"), ("other", "x")],
        );
        std::fs::write(folder.join("http_127.0.0.1_40004.localstorage"), "damaged").unwrap();
        let damaged = std::fs::File::options()
            .write(true)
            .open(folder.join("http_127.0.0.1_40004.localstorage"))
            .unwrap();
        damaged
            .set_modified(SystemTime::now() - Duration::from_secs(400))
            .unwrap();

        import(&folder, &settings);
        let kept = page_settings::read(&settings).unwrap();
        assert_eq!(kept["rommarcade.sort"], "new");
        assert_eq!(kept.len(), 2, "{kept:?}");
        let games: Value = serde_json::from_str(kept[PINNED].as_str().unwrap()).unwrap();
        assert_eq!(games, json!([pin(1, "Pokémon"), pin(2, "Crazy Taxi")]));
        assert!(!settings.with_extension("import").exists());

        // Only the first start does this: an unpinned game stays unpinned.
        page_settings::save(&settings, json!({PINNED: "[]"}).as_object().unwrap()).unwrap();
        import(&folder, &settings);
        assert_eq!(page_settings::read(&settings).unwrap()[PINNED], "[]");
    }
}
