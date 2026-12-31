//! Several RomM accounts on one server (#679): adding one, and switching.
//!
//! The first account keeps everything where it was before there were others.
//! Each one added after it has a folder of its own for its play history and
//! its RetroArch saves, and its own copy of whatever is cached per server.

use std::path::{Path, PathBuf};
use std::sync::{Arc, PoisonError};

use serde_json::{json, Value};

use super::core::{int_of, or_empty, CommandError, CoreState};
use super::emulation::away;
use super::uploads::forget_lists;
use crate::domain::config::{own_account, truthy, ConfigStore};
use crate::domain::romm::{RomMClient, RomMError};
use crate::domain::saves::Account;
use crate::domain::state::{folder_name, Servers};

/// The active account's own folder; `None` for the first account, which uses
/// the app's and the emulators' usual ones.
pub fn own_folder(config: &ConfigStore, data: &Path) -> Option<PathBuf> {
    let server = config.active_server()?;
    let user = own_account(&server)?;
    let id = folder_name(&or_empty(server.get("id")));
    let folder = data.join("servers").join(id).join("users");
    Some(folder.join(user.to_string()))
}

/// The saved servers, for what is kept apart for each.
pub fn saved_servers(config: &ConfigStore) -> Servers {
    let config = config.get();
    let active = or_empty(config.get("active_server"));
    let rows = config["servers"].as_array().into_iter().flatten();
    let rows: Vec<(String, String)> = rows
        .map(|server| (or_empty(server.get("id")), or_empty(server.get("url"))))
        .collect();
    Servers {
        active: rows
            .iter()
            .find(|(id, _)| *id == active)
            .cloned()
            .unwrap_or_default(),
        ids: rows.into_iter().map(|(id, _)| id).collect(),
    }
}

fn client_for(server: &Value, auth: &Value) -> Result<RomMClient, CommandError> {
    let verify = server.get("tls_verify").map(truthy).unwrap_or(true);
    let url = or_empty(server.get("url"));
    RomMClient::new(&url, Some(auth.clone()), verify, None).map_err(CommandError::from_config)
}

fn who(client: &RomMClient) -> Result<(i64, String), CommandError> {
    let me = client.me().map_err(|error| {
        if error.status == 403 {
            let message = "This token can't read its own profile, so RomMArcade can't tell whose \
                           it is. Pair again, or use a token with the me.read permission.";
            return CommandError::new(409, message);
        }
        CommandError::from_romm(error)
    })?;
    let (id, name) = (int_of(me.get("id")), or_empty(me.get("username")));
    if id <= 0 {
        return Err(CommandError::new(
            502,
            "RomM did not say whose sign-in this is.",
        ));
    }
    Ok((id, name))
}

/// Whether this server was set up with more than one account.
pub fn has_accounts(server: &Value) -> bool {
    server["accounts"]
        .as_array()
        .is_some_and(|rows| !rows.is_empty())
}

/// What was read as one account is not the next one's.
fn forget(core: &CoreState) {
    forget_lists(core);
    *core.notes.lock().unwrap_or_else(PoisonError::into_inner) = Default::default();
}

fn answer(core: &CoreState) -> Value {
    json!({
        "config": core.status.config().masked(),
        "status": core.status.server_status(true),
    })
}

/// Nothing may be playing or syncing while the player changes: the time and
/// the save of a game belong to whoever started it.
pub(super) fn between_games<T>(
    core: &CoreState,
    change: impl FnOnce() -> Result<T, CommandError>,
) -> Result<T, CommandError> {
    let _still = core.play.hold_still()?;
    let _saves = core.saves.one_at_a_time();
    let out = change()?;
    forget(core);
    Ok(out)
}

/// Who the server's one sign-in belongs to.
fn present(server: &Value) -> Result<(i64, String), CommandError> {
    let auth = server.get("auth").filter(|auth| auth.is_object());
    let auth = auth.cloned().unwrap_or(json!({"mode": "none"}));
    who(&client_for(server, &auth)?).map_err(|mut error| {
        let why = std::mem::take(&mut error.error);
        error.error = format!("RomMArcade could not check who is signed in now. {why}");
        error
    })
}

/// Whether another account can be added to the server at an address.
pub fn ready_for_another(config: &ConfigStore, url: &str) -> Result<(), CommandError> {
    let server = config.server_at(url).ok_or_else(|| {
        CommandError::new(409, "Save this server before you add an account to it.")
    })?;
    if !has_accounts(&server) {
        present(&server)?;
    }
    Ok(())
}

/// Sign another account in on a saved server and switch to it.
pub fn add(core: &CoreState, server: &Value, auth: &Value) -> Result<Value, CommandError> {
    let config = core.status.config();
    let id = or_empty(server.get("id"));
    let auth =
        crate::domain::config::validate_auth(Some(auth)).map_err(CommandError::from_config)?;
    if auth["mode"] == "none" {
        return Err(CommandError::new(
            400,
            "Choose how the other account signs in.",
        ));
    }
    let (user, name) = who(&client_for(server, &auth)?)?;
    let first = if has_accounts(server) {
        None
    } else {
        // Its saves are the ones already on this machine, so it has to be known.
        let (user, name) = present(server)?;
        let me = json!({"id": user, "username": name});
        if let Some(me) = Account::new(&or_empty(server.get("url")), &me) {
            core.saves.meet(&id, &me)?;
        }
        Some((user, name))
    };
    between_games(core, || {
        if let Some((user, name)) = &first {
            let auth = server
                .get("auth")
                .cloned()
                .unwrap_or(json!({"mode": "none"}));
            config
                .put_account(&id, *user, name, &auth)
                .map_err(CommandError::from_config)?;
        }
        config
            .put_account(&id, user, &name, &auth)
            .and_then(|()| config.activate_server(&id))
            .map_err(CommandError::from_config)
    })?;
    Ok(answer(core))
}

/// A sign-in saved for a server that has accounts is one of theirs, or a new
/// one: it must not put one player's name on another's folder.  Asked before
/// anything is written.
pub fn whose(
    server: &Value,
    url: &str,
    auth: &Value,
) -> Result<Option<(i64, String)>, CommandError> {
    if !has_accounts(server)
        || (server["auth"] == *auth && (url.is_empty() || server["url"] == url))
    {
        return Ok(None);
    }
    let mut asked = server.clone();
    if !url.is_empty() {
        asked["url"] = json!(url);
    }
    who(&client_for(&asked, auth)?).map(Some)
}

/// Switch to another account of the active server.
pub fn switch(core: &CoreState, user: i64) -> Result<Value, CommandError> {
    let config = core.status.config();
    let server = config.active_server().unwrap_or(Value::Null);
    let rows = server["accounts"].as_array().into_iter().flatten();
    let row = rows.into_iter().find(|row| int_of(row.get("id")) == user);
    let row = row.ok_or_else(|| CommandError::new(404, "That account is not signed in here."))?;
    let name = or_empty(row.get("name"));
    // Without RomM the player can still change; a refused sign-in can't play.
    let refused = |error: &RomMError| error.status == 401;
    match client_for(&server, &row["auth"])?.me() {
        Err(error) if refused(&error) => {
            let message = format!(
                "RomM no longer accepts {name}'s sign-in. Add the account again in Settings, Server."
            );
            return Err(CommandError::new(409, message));
        }
        Ok(me) if int_of(me.get("id")) != user => {
            let message = format!(
                "This sign-in is no longer {name}'s. Add the account again in Settings, Server."
            );
            return Err(CommandError::new(409, message));
        }
        _ => {}
    }
    between_games(core, || {
        config
            .use_account(&or_empty(server.get("id")), user)
            .map_err(CommandError::from_config)
    })?;
    Ok(answer(core))
}

/// Sign an account out here.  Its folder stays, for when it comes back.
pub fn remove(core: &CoreState, user: i64) -> Result<Value, CommandError> {
    let config = core.status.config();
    config
        .remove_account(&active(config), user)
        .map_err(CommandError::from_config)?;
    Ok(answer(core))
}

fn active(config: &ConfigStore) -> String {
    let server = config.active_server().unwrap_or(Value::Null);
    or_empty(server.get("id"))
}

#[tauri::command]
pub async fn core_account_add(
    core: tauri::State<'_, Arc<CoreState>>,
    body: Value,
) -> Result<Value, CommandError> {
    away(core, move |core| {
        let server = core
            .status
            .config()
            .active_server()
            .ok_or_else(|| CommandError::new(409, "No RomM server is configured yet."))?;
        add(core, &server, &body["auth"])
    })
    .await
}

#[tauri::command]
pub async fn core_account_use(
    core: tauri::State<'_, Arc<CoreState>>,
    id: i64,
) -> Result<Value, CommandError> {
    away(core, move |core| switch(core, id)).await
}

#[tauri::command]
pub async fn core_account_remove(
    core: tauri::State<'_, Arc<CoreState>>,
    id: i64,
) -> Result<Value, CommandError> {
    away(core, move |core| remove(core, id)).await
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::commands::core::active_server_id;
    use crate::commands::core::tests::{core_for, stub_log, temp_dir};

    fn me(id: i64, name: &str) -> (u16, Value) {
        (200, json!({"id": id, "username": name}))
    }

    fn token(name: &str) -> Value {
        json!({"mode": "token", "token": format!("rmm_{name}")})
    }

    fn server(core: &CoreState) -> Value {
        core.status.config().active_server().unwrap()
    }

    #[test]
    fn a_second_account_gets_its_own_folder_and_the_first_keeps_what_it_had() {
        let dir = temp_dir("accounts");
        let (url, _) = stub_log(vec![me(2, "bob"), me(1, "alice")]);
        let core = core_for(&dir, &url);
        let config = core.status.config();
        assert_eq!(active_server_id(config), "srv1");
        assert_eq!(own_folder(config, &dir), None);

        add(&core, &server(&core), &token("bob")).unwrap();
        assert_eq!(active_server_id(config), "srv1-u2");
        assert_eq!(
            own_folder(config, &dir),
            Some(dir.join("servers/srv1/users/2"))
        );
        assert_eq!(server(&core)["auth"]["token"], "rmm_bob");

        // Nobody is asked: RomM is out of reach, and playing goes on.
        let answer = switch(&core, 1).unwrap();
        assert_eq!(active_server_id(config), "srv1");
        assert_eq!(own_folder(config, &dir), None);
        assert_eq!(server(&core)["auth"]["token"], "rmm_token");
        assert!(!answer.to_string().contains("rmm_"), "{answer}");
        assert_eq!(answer["config"]["servers"][0]["accounts"][1]["name"], "bob");

        // The one in use stays; another can go, and keeps its folder's number.
        assert_eq!(remove(&core, 1).unwrap_err().status, 400);
        remove(&core, 2).unwrap();
        assert_eq!(switch(&core, 2).unwrap_err().status, 404);
        config.put_account("srv1", 2, "bob", &token("bob")).unwrap();
        assert_eq!(active_server_id(config), "srv1-u2");
        // So does the first one, whoever is here when it comes back.
        remove(&core, 1).unwrap();
        config.put_account("srv1", 1, "alice", &token("a")).unwrap();
        assert_eq!(active_server_id(config), "srv1");
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn a_switch_is_refused_while_a_game_starts_or_the_sign_in_is_not_theirs() {
        let dir = temp_dir("accounts-refused");
        let (url, _) = stub_log(vec![(401, json!({})), me(9, "mallory"), me(1, "alice")]);
        let core = core_for(&dir, &url);
        let config = core.status.config();
        for (id, name) in [(1, "alice"), (2, "bob")] {
            config.put_account("srv1", id, name, &token(name)).unwrap();
        }
        assert!(switch(&core, 1)
            .unwrap_err()
            .error
            .contains("no longer accepts"));
        assert!(switch(&core, 1)
            .unwrap_err()
            .error
            .contains("no longer alice"));
        let starting = core.play.hold_still().unwrap();
        assert_eq!(switch(&core, 1).unwrap_err().status, 409);
        assert_eq!(active_server_id(config), "srv1-u2");
        drop(starting);
        switch(&core, 1).unwrap();
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn a_sign_in_saved_for_one_of_several_accounts_is_checked_first() {
        let (url, _) = stub_log(vec![me(2, "bob")]);
        let plain = json!({"url": url, "auth": token("alice")});
        assert_eq!(whose(&plain, "", &token("bob")).unwrap(), None);
        let mut several = plain.clone();
        several["accounts"] = json!([{"id": 1}]);
        assert_eq!(whose(&several, &url, &token("alice")).unwrap(), None);
        let found = whose(&several, &url, &token("bob")).unwrap();
        assert_eq!(found, Some((2, "bob".into())));
    }
}
