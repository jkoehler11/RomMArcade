//! The theme store: the `themes/` folder of RomMArcade's own repository, so a
//! new theme needs no new release.
//!
//! `themes/index.json` (written by `tools/theme_index.py`) names every theme's
//! files with their size and checksum.  Only files a theme can use are taken,
//! only when they match, and a theme is put in place whole or not at all.  A
//! folder the store did not make is never touched: `.store.json` marks its own.

use std::io::Read;
use std::path::{Path, PathBuf};
use std::sync::{Mutex, MutexGuard, PoisonError};
use std::time::{Duration, Instant};

use serde_json::{json, Value};

use super::themes::{self, is_id};
use super::updates::sha256_hex;

const HOME: &str = "https://raw.githubusercontent.com/jkoehler11/RomMArcade/main/themes";
/// The shape of the index this version reads.
const FORMAT: u64 = 1;
const MARK: &str = ".store.json";
const INDEX_LIMIT: u64 = 2 * 1024 * 1024;
const FILES_MAX: usize = 300;
const THEME_LIMIT: u64 = 64 * 1024 * 1024;
const TTL: Duration = Duration::from_secs(300);
const TIMEOUT: Duration = Duration::from_secs(30);

pub struct Failure {
    pub status: u16,
    pub message: String,
}

fn failure(status: u16, message: impl Into<String>) -> Failure {
    Failure {
        status,
        message: message.into(),
    }
}

struct Item {
    path: String,
    size: u64,
    sha256: String,
}

pub struct Store {
    home: String,
    root: PathBuf,
    seen: Mutex<Option<(Instant, Vec<Value>)>>,
    /// One theme is put in place or taken away at a time.
    changing: Mutex<()>,
}

fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

/// The files of one theme in the index; `None` when any of them is not one the
/// store may write.
fn items(theme: &Value) -> Option<Vec<Item>> {
    let rows = theme["files"].as_array()?;
    let mut out = Vec::new();
    for row in rows {
        let item = Item {
            path: row["path"].as_str()?.to_string(),
            size: row["size"].as_u64()?,
            sha256: row["sha256"].as_str()?.to_string(),
        };
        let known = item.path == "theme.json" || themes::is_file_name(&item.path);
        if !known || item.size > themes::FILE_LIMIT || item.sha256.len() != 64 {
            return None;
        }
        out.push(item);
    }
    let whole = out.iter().any(|item| item.path == "theme.json");
    let size: u64 = out.iter().map(|item| item.size).sum();
    (whole && out.len() <= FILES_MAX && size <= THEME_LIMIT).then_some(out)
}

/// What the store put in a folder; `None` for a folder it did not make.
fn mark(folder: &Path) -> Option<String> {
    let text = std::fs::read(folder.join(MARK)).ok()?;
    let mark: Value = serde_json::from_slice(&text).ok()?;
    Some(mark["digest"].as_str().unwrap_or("").to_string())
}

pub fn is_from_store(folder: &Path) -> bool {
    mark(folder).is_some()
}

impl Store {
    pub fn new(root: PathBuf) -> Self {
        // For trying a theme before it is in the repository.
        let home = std::env::var("ROMMARCADE_THEME_STORE").unwrap_or_default();
        let home = if home.is_empty() { HOME } else { &home };
        Self::at(home, root)
    }

    fn at(home: &str, root: PathBuf) -> Self {
        Store {
            home: home.trim_end_matches('/').to_string(),
            root,
            seen: Mutex::default(),
            changing: Mutex::default(),
        }
    }

    fn fetch(&self, path: &str, limit: u64) -> Result<Vec<u8>, String> {
        let client = super::tls::roots(reqwest::blocking::Client::builder())
            .timeout(TIMEOUT)
            .user_agent(super::romm::USER_AGENT)
            .build()
            .map_err(|error| error.to_string())?;
        let url = format!("{}/{}", self.home, path.replace(' ', "%20"));
        let answer = client
            .get(url)
            .send()
            .and_then(|answer| answer.error_for_status())
            .map_err(|error| error.to_string())?;
        let mut body = Vec::new();
        answer
            .take(limit + 1)
            .read_to_end(&mut body)
            .map_err(|error| error.to_string())?;
        if body.len() as u64 > limit {
            return Err(format!("{path} is larger than expected"));
        }
        Ok(body)
    }

    fn index(&self) -> Result<Vec<Value>, Failure> {
        if let Some((at, themes)) = lock(&self.seen).as_ref() {
            if at.elapsed() < TTL {
                return Ok(themes.clone());
            }
        }
        let body = self.fetch("index.json", INDEX_LIMIT).map_err(|error| {
            println!("rommarcade: theme store: {error}");
            failure(
                502,
                "The theme store didn't answer. The themes you have still work. Check this \
                 machine's internet connection, then try again.",
            )
        })?;
        let index: Value = serde_json::from_slice(&body).unwrap_or(Value::Null);
        let rows = index["themes"]
            .as_array()
            .filter(|_| index["format"] == FORMAT);
        let Some(rows) = rows else {
            return Err(failure(
                502,
                "This RomMArcade can't read the theme store's list. The themes you have still \
                 work. Update RomMArcade to use the store.",
            ));
        };
        let good = |row: &&Value| row["id"].as_str().is_some_and(is_id) && items(row).is_some();
        let themes: Vec<Value> = rows.iter().filter(good).cloned().collect();
        *lock(&self.seen) = Some((Instant::now(), themes.clone()));
        Ok(themes)
    }

    fn theme(&self, id: &str) -> Result<Value, Failure> {
        let found = self.index()?.into_iter().find(|row| row["id"] == id);
        found.ok_or_else(|| failure(404, "The theme store doesn't have this theme any more."))
    }

    fn state(&self, theme: &Value) -> &'static str {
        let folder = self.root.join(theme["id"].as_str().unwrap_or(""));
        match mark(&folder) {
            Some(digest) if theme["digest"] == digest.as_str() => "installed",
            Some(_) => "update",
            // A folder of the person's own with the same name.
            None if folder.exists() => "taken",
            None => "",
        }
    }

    /// `GET /api/theme-store`.
    pub fn list(&self) -> Result<Value, Failure> {
        let rows = self.index()?;
        let rows = rows.iter().map(|theme| {
            let size: u64 = items(theme).iter().flatten().map(|item| item.size).sum();
            json!({
                "id": theme["id"], "name": theme["name"], "author": theme["author"],
                "description": theme["description"], "colors": theme["colors"],
                "app": theme["app"],
                "preview": theme["preview"].as_str().is_some_and(|path| !path.is_empty()),
                "size": size, "state": self.state(theme),
            })
        });
        Ok(json!({"themes": rows.collect::<Vec<_>>()}))
    }

    /// The picture of a theme in the store, and what it is.
    pub fn preview(&self, id: &str) -> Result<(Vec<u8>, &'static str), Failure> {
        let theme = self.theme(id)?;
        let name = theme["preview"].as_str().unwrap_or("");
        let item = items(&theme)
            .into_iter()
            .flatten()
            .find(|item| item.path == name);
        let kind = themes::kind(name).filter(|kind| kind.starts_with("image/"));
        let (Some(item), Some(kind)) = (item, kind) else {
            return Err(failure(404, "This theme has no picture."));
        };
        Ok((self.take(id, &item)?, kind))
    }

    fn take(&self, id: &str, item: &Item) -> Result<Vec<u8>, Failure> {
        let body = self
            .fetch(&format!("{id}/{}", item.path), item.size)
            .map_err(|error| {
                println!("rommarcade: theme store: {id}: {error}");
                failure(
                    502,
                    "The theme didn't download, so nothing changed. Check this machine's internet \
                     connection, then try again.",
                )
            })?;
        if sha256_hex(&body) != item.sha256 {
            // The list may be older than the file: read it again next time.
            *lock(&self.seen) = None;
            return Err(failure(
                502,
                "A file of the theme isn't the one the store lists, so nothing changed. Try again \
                 in a few minutes.",
            ));
        }
        Ok(body)
    }

    /// Get a theme, or its newer version.
    pub fn install(&self, id: &str) -> Result<(), Failure> {
        let _one = lock(&self.changing);
        let theme = self.theme(id)?;
        if self.state(&theme) == "taken" {
            return Err(failure(
                409,
                format!(
                    "You already have a theme folder called {id} that isn't from the store, so \
                     nothing changed. Rename that folder first."
                ),
            ));
        }
        let staged = self.root.join(format!(".new-{id}"));
        let _ = std::fs::remove_dir_all(&staged);
        let done = self.stage(id, &theme, &staged).and_then(|()| {
            self.swap(id, &staged)
                .map_err(|error| self.unwritten(&error))
        });
        let _ = std::fs::remove_dir_all(&staged);
        done
    }

    fn unwritten(&self, error: &std::io::Error) -> Failure {
        let root = self.root.display();
        failure(
            500,
            format!("The theme can't be saved in {root}, so nothing changed: {error}"),
        )
    }

    fn stage(&self, id: &str, theme: &Value, staged: &Path) -> Result<(), Failure> {
        let write = |name: &str, body: &[u8]| {
            let path = staged.join(name);
            path.parent()
                .map_or(Ok(()), std::fs::create_dir_all)
                .and_then(|()| std::fs::write(&path, body))
                .map_err(|error| self.unwritten(&error))
        };
        for item in items(theme).unwrap_or_default() {
            write(&item.path, &self.take(id, &item)?)?;
        }
        themes::manifest(staged).map_err(|error| failure(502, error))?;
        let mark = json!({"digest": theme["digest"]}).to_string();
        write(MARK, mark.as_bytes())
    }

    /// The staged folder in the theme's place, or the old one back in it.
    fn swap(&self, id: &str, staged: &Path) -> std::io::Result<()> {
        let folder = self.root.join(id);
        let old = self.root.join(format!(".old-{id}"));
        let _ = std::fs::remove_dir_all(&old);
        let had = folder.exists();
        if had {
            std::fs::rename(&folder, &old)?;
        }
        if let Err(error) = std::fs::rename(staged, &folder) {
            if had {
                let _ = std::fs::rename(&old, &folder);
            }
            return Err(error);
        }
        let _ = std::fs::remove_dir_all(&old);
        Ok(())
    }

    /// Take away a theme the store put here.
    pub fn remove(&self, id: &str) -> Result<(), Failure> {
        let _one = lock(&self.changing);
        let folder = self.root.join(id);
        if !is_id(id) || !is_from_store(&folder) {
            return Err(failure(
                409,
                "This theme isn't from the store, so RomMArcade leaves it alone. Delete its \
                 folder to remove it.",
            ));
        }
        std::fs::remove_dir_all(&folder).map_err(|error| {
            let folder = folder.display();
            failure(500, format!("{folder} can't be deleted: {error}"))
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::commands::core::tests::temp_dir;
    use std::collections::HashMap;
    use std::io::{BufRead, BufReader, Write};
    use std::net::TcpListener;
    use std::sync::Arc;

    type Site = Arc<Mutex<HashMap<String, Vec<u8>>>>;

    fn site() -> (Site, String) {
        let files = Site::default();
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("http://{}", listener.local_addr().unwrap());
        let served = files.clone();
        std::thread::spawn(move || {
            for stream in listener.incoming() {
                let mut stream = stream.unwrap();
                let mut lines = BufReader::new(stream.try_clone().unwrap()).lines();
                let first = lines.next().unwrap().unwrap();
                while lines.next().is_some_and(|line| !line.unwrap().is_empty()) {}
                let path = first.split(' ').nth(1).unwrap()[1..].to_string();
                let body = lock(&served).get(&path).cloned();
                let status = if body.is_some() { "200 OK" } else { "404 No" };
                let body = body.unwrap_or_default();
                let length = body.len();
                let _ = write!(
                    stream,
                    "HTTP/1.1 {status}\r\nContent-Length: {length}\r\nConnection: close\r\n\r\n"
                );
                let _ = stream.write_all(&body);
            }
        });
        (files, url)
    }

    /// Put a theme with these files on the site, listed as they are.
    fn publish(site: &Site, digest: &str, files: &[(&str, &str)]) {
        let rows: Vec<Value> = files
            .iter()
            .map(|(path, text)| {
                json!({"path": path, "size": text.len(), "sha256": sha256_hex(text.as_bytes())})
            })
            .collect();
        let theme = json!({
            "id": "dusk", "name": "Dusk", "author": "Ann", "description": "", "colors": {},
            "app": {"scheme": "light"}, "preview": "preview.png", "digest": digest, "files": rows,
        });
        let index = json!({"format": 1, "themes": [theme]});
        let mut site = lock(site);
        site.insert("index.json".into(), index.to_string().into_bytes());
        for (path, text) in files {
            site.insert(format!("dusk/{path}"), text.as_bytes().to_vec());
        }
    }

    fn state(store: &Store) -> String {
        *lock(&store.seen) = None;
        let list = store.list().ok().unwrap();
        list["themes"][0]["state"].as_str().unwrap_or("none").into()
    }

    const FILES: [(&str, &str); 3] = [
        ("theme.json", "{\"name\": \"Dusk\"}"),
        ("art/logo.svg", "<svg/>"),
        ("preview.png", "png"),
    ];

    #[test]
    fn a_theme_is_got_updated_and_removed() {
        let (site, url) = site();
        let root = temp_dir("theme-store").join("themes");
        let store = Store::at(&url, root.clone());
        publish(&site, "one", &FILES);
        assert_eq!(state(&store), "");
        assert_eq!(
            store.preview("dusk").ok().unwrap(),
            (b"png".to_vec(), "image/png")
        );
        assert_eq!(
            store.list().ok().unwrap()["themes"][0]["app"]["scheme"],
            "light"
        );
        assert!(store.install("dusk").is_ok());
        assert_eq!(state(&store), "installed");
        let mine = themes::list(&root);
        assert_eq!(mine["themes"].as_array().unwrap().len(), 1);
        assert_eq!(mine["themes"][0]["store"], true);
        assert_eq!(
            mine["themes"][0]["files"],
            json!(["art/logo.svg", "preview.png"])
        );
        // A new version without the logo.
        publish(&site, "two", &[FILES[0], FILES[2]]);
        assert_eq!(state(&store), "update");
        assert!(store.install("dusk").is_ok());
        assert_eq!(state(&store), "installed");
        assert!(!root.join("dusk/art").exists());
        assert!(store.remove("dusk").is_ok());
        assert_eq!(std::fs::read_dir(&root).unwrap().count(), 0);
    }

    #[test]
    fn a_wrong_or_missing_file_changes_nothing() {
        let (site, url) = site();
        let root = temp_dir("theme-store-bad").join("themes");
        let store = Store::at(&url, root.clone());
        publish(&site, "one", &FILES);
        assert!(store.install("dusk").is_ok());
        publish(&site, "two", &FILES);
        *lock(&store.seen) = None;
        lock(&site).insert("dusk/art/logo.svg".into(), b"<not/>".to_vec());
        assert!(store.install("dusk").is_err());
        lock(&site).remove("dusk/art/logo.svg");
        assert!(store.install("dusk").is_err());
        let logo = std::fs::read_to_string(root.join("dusk/art/logo.svg")).unwrap();
        assert_eq!(logo, "<svg/>");
        assert_eq!(std::fs::read_dir(&root).unwrap().count(), 1);
    }

    #[test]
    fn a_folder_of_ones_own_is_left_alone() {
        let (site, url) = site();
        let root = temp_dir("theme-store-own").join("themes");
        std::fs::create_dir_all(root.join("dusk")).unwrap();
        std::fs::write(root.join("dusk/theme.json"), "{}").unwrap();
        let store = Store::at(&url, root.clone());
        publish(&site, "one", &FILES);
        assert_eq!(state(&store), "taken");
        assert_eq!(store.install("dusk").err().unwrap().status, 409);
        assert_eq!(store.remove("dusk").err().unwrap().status, 409);
        assert_eq!(store.remove("..").err().unwrap().status, 409);
        let own = std::fs::read_to_string(root.join("dusk/theme.json")).unwrap();
        assert_eq!(own, "{}");
    }

    #[test]
    fn what_a_theme_may_not_hold_is_not_listed() {
        let (site, url) = site();
        let store = Store::at(&url, temp_dir("theme-store-list").join("themes"));
        for name in [
            "run.js",
            "../x.png",
            "/x.png",
            "a\\x.png",
            ".store.json",
            "C:x.png",
        ] {
            publish(&site, "one", &[FILES[0], (name, "x")]);
            assert_eq!(state(&store), "none", "{name}");
        }
        publish(&site, "one", &FILES[1..]);
        assert_eq!(state(&store), "none", "no theme.json");
        // A list from the future, and no list.
        lock(&site).insert(
            "index.json".into(),
            b"{\"format\": 2, \"themes\": []}".to_vec(),
        );
        *lock(&store.seen) = None;
        assert!(store.list().err().unwrap().message.contains("Update"));
        lock(&site).clear();
        assert!(store
            .list()
            .err()
            .unwrap()
            .message
            .contains("didn't answer"));
    }
}
