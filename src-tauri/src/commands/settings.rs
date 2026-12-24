//! `PUT /api/config`: what the settings page saves.

use std::sync::{Arc, PoisonError};

use serde_json::{json, Value};

use super::core::{emulation_status_from, or_empty, CommandError, CoreState};
use super::emulation::away;
use super::shelf::discard_saved;
use super::uploads::forget_lists;
use crate::domain::config::truthy;

/// The page shows secrets as bullets; those mean "the one you have".
fn unmask(auth: &Value, stored: &Value) -> Value {
    let mut auth = auth.clone();
    for key in ["token", "password"] {
        if or_empty(auth.get(key)).contains('•') {
            auth[key] = json!(or_empty(stored.get(key)));
        }
    }
    auth
}

fn save_server(core: &CoreState, incoming: &Value) -> Result<(), CommandError> {
    let config = core.status.config();
    let active = config.active_server().unwrap_or(Value::Null);
    let stored = Some(active["auth"].clone())
        .filter(truthy)
        .unwrap_or(json!({"mode": "none"}));
    let auth = match incoming.get("auth").filter(|auth| auth.is_object()) {
        Some(auth) => unmask(auth, &stored),
        None => stored,
    };
    let id = active["id"].as_str();
    let url = or_empty(incoming.get("url"));
    let whose = super::accounts::whose(&active, &url, &auth)?;
    if let (Some((user, name)), Some(id)) = (whose, id) {
        // Changing who is signed in is a switch, with what that asks for.
        super::accounts::between_games(core, || {
            config
                .put_account(id, user, &name, &auth)
                .map_err(CommandError::from_config)
        })?;
    }
    let saved = if !url.is_empty() {
        let name = or_empty(incoming.get("name"));
        config.add_server(&url, Some(&auth), &name, true, id)
    } else if let Some(id) = id {
        config.update_server(id, &json!({"auth": auth}))
    } else {
        return Ok(());
    };
    let saved = saved.map_err(CommandError::from_config)?;
    // What was read is kept by profile, and this profile may now be another
    // server or another account.
    if let Some(id) = id.filter(|_| saved["url"] != active["url"]) {
        discard_saved(core, id);
    }
    forget_lists(core);
    *core.notes.lock().unwrap_or_else(PoisonError::into_inner) = Default::default();
    Ok(())
}

pub fn save_from(core: &CoreState, body: &Value) -> Result<Value, CommandError> {
    let config = core.status.config();
    let has_pin = truthy(&config.get()["lock"]["pin_hash"]);
    if truthy(&body["lock"]["enabled"]) && !has_pin {
        // A cabinet without a PIN is one a child can leave.
        return Err(CommandError::new(
            400,
            "Set a PIN before turning Big Picture on.",
        ));
    }
    if truthy(&body["server"]) {
        save_server(core, &body["server"])?;
    }
    config.update(body).map_err(CommandError::from_config)?;
    let active = or_empty(body.get("active_server"));
    if !active.is_empty() {
        config
            .activate_server(&active)
            .map_err(CommandError::from_config)?;
    }
    if body.get("emulation").is_some() || body.get("library").is_some() {
        core.emulation.changed();
    }
    let mut out = json!({
        "config": config.masked(),
        "status": core.status.server_status(true),
        "emulation": emulation_status_from(&core.native, config),
    });
    // A shorter unlock time ends the session that saved it: the answer says so.
    for (name, state) in core.operator.both_states(config) {
        out[name] = state;
    }
    Ok(out)
}

#[tauri::command]
pub async fn core_config_save(
    core: tauri::State<'_, Arc<CoreState>>,
    body: Value,
) -> Result<Value, CommandError> {
    away(core, move |core| save_from(core, &body)).await
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::commands::core::tests::{core_for, temp_dir};

    #[test]
    fn a_save_keeps_masked_secrets_and_answers_with_the_new_state() {
        let mut core = core_for(&temp_dir("settings"), "http://127.0.0.1:1");
        core.cache_dir = temp_dir("settings-cache");
        let id = core.status.config().active_server().unwrap()["id"].clone();
        let id = id.as_str().unwrap();
        let saved = core.cache_dir.join(format!("libraries/{id}.json"));
        std::fs::create_dir_all(saved.parent().unwrap()).unwrap();
        std::fs::write(&saved, "{}").unwrap();
        core.shelf.put(id, vec![json!({"id": 1})]);
        let body = json!({
            "server": {"url": "http://127.0.0.1:2", "name": "Two",
                       "auth": {"mode": "token", "token": "••••••••"}},
            "ui": {"theme": "crt"},
            "unknown": {"x": 1},
        });
        let answer = save_from(&core, &body).unwrap();
        let config = core.status.config().get();
        assert_eq!(config["servers"].as_array().unwrap().len(), 1);
        assert_eq!(config["servers"][0]["url"], "http://127.0.0.1:2");
        assert_eq!(config["servers"][0]["auth"]["token"], "rmm_token");
        assert_eq!(config["ui"]["theme"], "crt");
        assert!(config.get("unknown").is_none());
        assert!(core.shelf.is_empty(), "another server's games are not kept");
        assert!(!saved.exists());
        assert!(!answer.to_string().contains("rmm_token"));
        assert_eq!(answer["lock"]["authorized"], false);
        let lock = json!({"lock": {"enabled": true}, "ui": {"theme": "x"}});
        assert_eq!(save_from(&core, &lock).unwrap_err().status, 400);
        assert_eq!(core.status.config().get()["ui"]["theme"], "crt");
    }
}
