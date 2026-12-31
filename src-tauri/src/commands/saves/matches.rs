//! Which saves are matched to which game, for each RomM server.
//!
//! RomM numbers its games per server, so game 7 of one is not game 7 of
//! another.  Matches live under `save_sync.by_server`, keyed `server:game`.
//! `save_sync.bindings` and `save_sync.refused`, by number alone until 0.32.4,
//! are read once and left as they are, for a version that still uses them.

use super::*;
use crate::domain::config::comparable_url;
use crate::domain::saves::Sightings;

/// Stands in for the server of a match nobody can place.
const UNPLACED: &str = "?";

/// The server a key is for: an added account has its server's matches.
pub(super) fn plain_server(key: &str) -> &str {
    match key.rsplit_once("-u") {
        Some((server, user))
            if !user.is_empty() && user.bytes().all(|byte| byte.is_ascii_digit()) =>
        {
            server
        }
        _ => key,
    }
}

/// The saved servers and what was synced with any, to tell which are one RomM.
struct Known {
    saved: HashMap<String, String>,
    seen: Sightings,
}

impl Known {
    fn new(config: &Value, record: &SyncRecord) -> Self {
        let rows = config["servers"].as_array().into_iter().flatten();
        let saved = rows.map(|row| {
            let url = or_empty(row.get("url"));
            let id = or_empty(row.get("id"));
            let id = if id.is_empty() { url.clone() } else { id };
            (id, comparable_url(&url))
        });
        Known {
            saved: saved.collect(),
            seen: record.sightings(plain_server),
        }
    }

    /// Whether two ids are one RomM: it was removed and added again, or it is
    /// saved by two addresses, which shows when both agreed on the very same
    /// save.  A shared user name alone does not say so.
    fn same(&self, one: &str, other: &str) -> bool {
        if one == other || self.seen.agree(one, other) {
            return true;
        }
        let urls = |id: &str| match self.saved.get(id) {
            Some(url) => HashSet::from([url.clone()]),
            None => self.seen.urls.get(id).cloned().unwrap_or_default(),
        };
        // Two saved servers never have one address.
        !urls(one).is_disjoint(&urls(other))
    }

    /// Every id the server goes by, its own first.
    fn names(&self, server: &str) -> Vec<String> {
        let all: BTreeSet<&String> = self.saved.keys().chain(&self.seen.servers).collect();
        let others = all.into_iter().filter(|id| *id != server);
        let others = others.filter(|id| self.same(server, id)).cloned();
        std::iter::once(server.to_string()).chain(others).collect()
    }

    /// Whose an old match for this game number is, when only one can be.
    fn owner(&self, rom: &str) -> Option<String> {
        let one_of = |ids: Vec<&String>| {
            let first = *ids.first()?;
            ids.iter()
                .all(|id| self.same(first, id))
                .then(|| first.clone())
        };
        let synced: Vec<_> = self.seen.synced(rom).collect();
        if synced.is_empty() {
            // Never synced: certain only when there was never another server.
            return one_of(self.saved.keys().chain(&self.seen.servers).collect());
        }
        one_of(synced)
    }
}

/// Every id this server's matches may be under.
pub(super) fn names_of_server(config: &ConfigStore, record: &SyncRecord, key: &str) -> Vec<String> {
    Known::new(&config.get(), record).names(plain_server(key))
}

/// Give the matches from before they were kept by server to the server they
/// came from, once.  One that could be either server's is no game's until the
/// operator says so again; what was refused stays refused on them all.
pub fn settle(config: &ConfigStore, record: &SyncRecord) -> Result<(), CommandError> {
    let waiting = |config: &Value| {
        let sync = &config["save_sync"];
        let old = ["bindings", "refused"].iter().any(|table| {
            let table = sync[table].as_object();
            table.is_some_and(|rows| !rows.is_empty())
        });
        let servers = config["servers"].as_array();
        old && sync["by_server"].is_null() && servers.is_some_and(|rows| !rows.is_empty())
    };
    if !waiting(&config.get()) {
        return Ok(());
    }
    let decide = |config: &Value| {
        if !waiting(config) {
            return None;
        }
        let known = Known::new(config, record);
        let mut out = json!({"bindings": {}, "refused": {}});
        for table in ["bindings", "refused"] {
            let rows = config["save_sync"][table].as_object();
            for (rom, saves) in rows.into_iter().flatten() {
                let owners = match known.owner(rom) {
                    Some(owner) => vec![owner],
                    None if table == "refused" => {
                        let all: BTreeSet<_> =
                            known.saved.keys().chain(&known.seen.servers).collect();
                        all.into_iter().cloned().collect()
                    }
                    None => {
                        log(format!(
                            "game {rom} is on more than one server, so its matched saves need \
                             matching again"
                        ));
                        vec![UNPLACED.to_string()]
                    }
                };
                for owner in owners {
                    out[table][format!("{owner}:{rom}")] = saves.clone();
                }
            }
        }
        Some(out)
    };
    config
        .settle_save_matches(decide)
        .map_err(CommandError::from_config)
}

fn table(config: &ConfigStore, table: &str) -> Vec<(String, i64, Vec<String>)> {
    let config = config.get();
    let rows = config["save_sync"]["by_server"][table].as_object();
    rows.into_iter()
        .flatten()
        .filter_map(|(key, saves)| {
            let (server, rom) = key.rsplit_once(':')?;
            Some((server.to_string(), rom.parse().ok()?, ids(saves).collect()))
        })
        .collect()
}

impl Game<'_> {
    fn is_here(&self, server: &str) -> bool {
        self.names.iter().any(|name| name == server)
    }

    /// The ids kept for one game of this server under `bindings` or `refused`.
    pub(super) fn owned(&self, kind: &str, rom_id: i64) -> HashSet<String> {
        let rows = table(self.config(), kind).into_iter();
        rows.filter(|(server, rom, _)| *rom == rom_id && self.is_here(server))
            .flat_map(|(_, _, saves)| saves)
            .collect()
    }

    /// Matched to another game of this server.
    pub(super) fn owned_elsewhere(&self) -> HashSet<String> {
        let rows = table(self.config(), "bindings").into_iter();
        rows.filter(|(server, rom, _)| *rom != self.id && self.is_here(server))
            .flat_map(|(_, _, saves)| saves)
            .collect()
    }

    /// Matched on another server, or before anyone kept which.
    pub(super) fn owned_abroad(&self) -> HashSet<String> {
        let rows = table(self.config(), "bindings").into_iter();
        rows.filter(|(server, _, _)| !self.is_here(server))
            .flat_map(|(_, _, saves)| saves)
            .collect()
    }

    pub(super) fn set_owned(
        &self,
        kind: &str,
        rom_id: i64,
        saves: impl IntoIterator<Item = String>,
    ) -> Result<(), CommandError> {
        self.config()
            .set_save_matches(kind, &self.names, rom_id, &sorted(saves))
            .map_err(CommandError::from_config)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::commands::core::tests::{core_for, temp_dir};

    fn setup(name: &str, servers: Value, sync: Value) -> (PathBuf, ConfigStore, SyncRecord) {
        let dir = temp_dir(name);
        let path = dir.join("matches-config.json");
        let data = json!({"servers": servers, "active_server": "a", "save_sync": sync});
        std::fs::write(&path, data.to_string()).unwrap();
        let record = SyncRecord::new(dir.join("save-sync.json"));
        (dir, ConfigStore::new(Some(path)), record)
    }

    fn agree(record: &SyncRecord, server: &str, url: &str, rom: i64, id: i64, hash: &str) {
        let me = Account::new(url, &json!({"id": 1, "username": "james"})).unwrap();
        record.meet(server, &me).unwrap();
        let save = LocalSave {
            slot: "autosave".into(),
            hash: hash.into(),
            path: format!("/saves/{rom}").into(),
            ..Default::default()
        };
        let agreed = record.agree(server, rom, &save, hash, &json!(id), Some(&me));
        agreed.unwrap();
    }

    fn server(id: &str) -> Value {
        json!({"id": id, "url": format!("http://{id}.example")})
    }

    fn matches(config: &ConfigStore) -> Value {
        config.get()["save_sync"]["by_server"].clone()
    }

    #[test]
    fn one_server_keeps_every_match_and_the_old_tables_stay() {
        let old = json!({"bindings": {"7": ["x"], "8": ["y"]}, "refused": {"9": ["z"]}});
        let (dir, config, record) = setup("matches-one", json!([server("a")]), old.clone());
        agree(&record, "a-u4", "http://a.example", 7, 1, "h");
        settle(&config, &record).unwrap();
        let wanted = json!({
            "bindings": {"a:7": ["x"], "a:8": ["y"]}, "refused": {"a:9": ["z"]},
        });
        assert_eq!(matches(&config), wanted);
        for table in ["bindings", "refused"] {
            assert_eq!(config.get()["save_sync"][table], old[table]);
        }
        // Only once: what was taken off since does not come back.
        let names = ["a".to_string()];
        config.set_save_matches("bindings", &names, 7, &[]).unwrap();
        settle(&config, &record).unwrap();
        assert!(matches(&config)["bindings"].get("a:7").is_none());
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn with_two_servers_a_match_goes_only_where_it_was_synced() {
        let old = json!({
            "bindings": {"7": ["x"], "8": ["y"], "9": ["z"], "10": ["w"]}, "refused": {"8": ["r"]},
        });
        let servers = json!([server("a"), server("b")]);
        let (dir, config, record) = setup("matches-two", servers, old);
        agree(&record, "a", "http://a.example", 7, 1, "h1");
        agree(&record, "b", "http://b.example", 10, 1, "h2");
        // Both synced an 8, with their own saves.
        agree(&record, "a", "http://a.example", 8, 2, "h3");
        agree(&record, "b", "http://b.example", 8, 3, "h3");
        settle(&config, &record).unwrap();
        let wanted = json!({
            "bindings": {"a:7": ["x"], "?:8": ["y"], "?:9": ["z"], "b:10": ["w"]},
            "refused": {"a:8": ["r"], "b:8": ["r"]},
        });
        assert_eq!(matches(&config), wanted);
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn one_romm_under_two_ids_is_one_server() {
        let old = json!({"bindings": {"8": ["y"]}});
        let servers = json!([server("a"), server("b"), server("c")]);
        let (dir, config, record) = setup("matches-same", servers, old);
        // The same save, by the address at home and the one outside.
        agree(&record, "a", "http://a.example", 8, 2, "h");
        agree(&record, "b", "http://b.example", 8, 2, "h");
        // Removed since, and added again as `c`.
        agree(&record, "gone", "http://c.example", 5, 9, "g");
        settle(&config, &record).unwrap();
        let placed = matches(&config)["bindings"].clone();
        assert!(placed.get("?:8").is_none(), "{placed}");
        assert_eq!(names_of_server(&config, &record, "b-u2"), ["b", "a"]);
        assert_eq!(names_of_server(&config, &record, "c"), ["c", "gone"]);
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn a_match_from_a_server_that_is_gone_is_not_the_next_ones() {
        let old = json!({"bindings": {"7": ["x"], "8": ["y"]}});
        let (dir, config, record) = setup("matches-gone", json!([server("a")]), old);
        agree(&record, "gone", "http://gone.example", 7, 1, "h");
        settle(&config, &record).unwrap();
        let wanted = json!({"gone:7": ["x"], "?:8": ["y"]});
        assert_eq!(matches(&config)["bindings"], wanted);
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn nothing_is_decided_before_there_is_a_server() {
        let old = json!({"bindings": {"7": ["x"]}});
        let (dir, config, record) = setup("matches-none", json!([]), old);
        settle(&config, &record).unwrap();
        assert!(matches(&config).is_null());
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn the_same_game_number_on_two_servers_has_its_own_saves() {
        let dir = temp_dir("matches-games");
        let core = core_for(&dir, "http://one.example");
        let game = |server: &str| Game {
            core: &core,
            client: active_client(core.status.config()).unwrap(),
            server: server.into(),
            names: vec![plain_server(server).into()],
            who: Who::Hidden,
            id: 7,
            rom: json!({"id": 7, "fs_name": "Game.iso"}),
            mapping: Value::Null,
        };
        let card = |id: &str, name: &str| {
            json!({
                "id": id, "kind": "memory_card", "emulator": "e", "format": "",
                "platform_scope": "specific", "path": format!("/cards/{name}"), "filename": name,
                "is_dir": false, "rom_key": "", "size_bytes": 5, "mtime": "",
            })
        };
        let inventory = Inventory {
            artifacts: vec![card("x", "Card1.bin"), card("y", "Card2.bin")],
            ..Default::default()
        };
        let (one, two) = (game("one"), game("two"));
        one.set_owned("bindings", 7, ["x".to_string()]).unwrap();
        assert_eq!(
            game("one-u3").owned("bindings", 7),
            one.owned("bindings", 7)
        );
        assert!(two.owned("bindings", 7).is_empty());

        let found = |game: &Game, held: &str| {
            let claims = game.claims(HashSet::from([held.to_string()]));
            let found = context(&game.rom, &inventory, "autosave", &claims);
            let saves: Vec<_> = found.saves.into_iter().map(|save| save.name).collect();
            (saves, found.bindable.len())
        };
        assert_eq!(found(&one, ""), (vec!["Card1.bin".to_string()], 1));
        // RomM holding a file of that name is no proof for a card another
        // server's game has, but the card can still be chosen by hand.
        assert_eq!(found(&two, "Card1.bin"), (vec![], 2));
        assert_eq!(found(&two, "Card2.bin").0, ["Card2.bin"]);
        two.learn(&inventory, &Default::default()).unwrap();
        assert_eq!(two.owned("bindings", 7), HashSet::from(["y".to_string()]));

        two.set_owned("bindings", 7, ["x".to_string()]).unwrap();
        assert_eq!(found(&two, "").0, ["Card1.bin"]);
        two.set_owned("bindings", 7, []).unwrap();
        assert_eq!(found(&one, "").0, ["Card1.bin"]);
        std::fs::remove_dir_all(dir).unwrap();
    }
}
