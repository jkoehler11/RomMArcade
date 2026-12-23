//! What RomM lets this machine do: the permissions RomMArcade asks for when it
//! pairs, each marked as granted, missing from the token, or missing from the
//! account behind it.

use std::collections::HashSet;
use std::sync::Arc;

use serde_json::{json, Value};

use crate::arcades::scope_words;
use crate::commands::core::{active_client, CommandError, CoreState};
use crate::domain::romm::{RomMClient, REQUESTED_SCOPES};

fn scopes_of(value: &Value, key: &str) -> Option<HashSet<String>> {
    let items = value.get(key)?.as_array()?;
    Some(
        items
            .iter()
            .filter_map(Value::as_str)
            .map(str::to_string)
            .collect(),
    )
}

/// The scopes of the token in use, or `None` when RomM's list can't tell.
///
/// RomM never says which token a request used. A paired token is bound to its
/// device and lists only that device's tokens, of which the newest pairing is the
/// one in use. A token made by hand lists the whole account's, so it is known
/// only when every unbound one has the same scopes.
fn token_scopes(tokens: &[Value]) -> Option<HashSet<String>> {
    let unbound: Vec<HashSet<String>> = tokens
        .iter()
        .filter(|token| token.get("device_id").is_none_or(Value::is_null))
        .map(|token| scopes_of(token, "scopes").unwrap_or_default())
        .collect();
    if let Some(first) = unbound.first() {
        return unbound
            .iter()
            .all(|scopes| scopes == first)
            .then(|| first.clone());
    }
    tokens
        .iter()
        .max_by_key(|token| token.get("id").and_then(Value::as_i64))
        .and_then(|token| scopes_of(token, "scopes"))
}

/// A refusal means the token can't read this, which is an answer of its own.
fn unless_refused<T>(
    answer: Result<T, crate::domain::romm::RomMError>,
) -> Result<Option<T>, CommandError> {
    match answer {
        Ok(value) => Ok(Some(value)),
        Err(error) if error.status == 403 => Ok(None),
        Err(error) => Err(CommandError::from_romm(error)),
    }
}

fn permissions_from(client: &RomMClient, by_token: bool) -> Result<Value, CommandError> {
    let unknown = json!({"known": false, "permissions": []});
    let Some(me) = unless_refused(client.me())? else {
        return Ok(unknown);
    };
    let account = scopes_of(&me, "oauth_scopes");
    let token = if by_token {
        let Some(tokens) = unless_refused(client.client_tokens())? else {
            return Ok(unknown);
        };
        token_scopes(&tokens)
    } else {
        account.clone()
    };
    let Some(token) = token else {
        return Ok(unknown);
    };
    let permissions: Vec<Value> = REQUESTED_SCOPES
        .iter()
        .map(|scope| {
            let account_has = account.as_ref().is_none_or(|held| held.contains(*scope));
            json!({
                "scope": scope,
                "words": scope_words(scope),
                "granted": account_has && token.contains(*scope),
                "account_has": account_has,
            })
        })
        .collect();
    Ok(json!({"known": true, "permissions": permissions}))
}

pub fn permissions_payload(core: &CoreState) -> Result<Value, CommandError> {
    let config = core.status.config();
    let client = active_client(config)?;
    let by_token = config
        .active_server()
        .is_some_and(|server| server["auth"]["mode"] == json!("token"));
    permissions_from(&client, by_token)
}

#[tauri::command]
pub async fn core_server_permissions(
    core: tauri::State<'_, Arc<CoreState>>,
) -> Result<Value, CommandError> {
    let core = core.inner().clone();
    tauri::async_runtime::spawn_blocking(move || permissions_payload(&core))
        .await
        .map_err(|error| CommandError::new(500, error.to_string()))?
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::commands::core::tests::stub_log;

    fn ask(answers: Vec<(u16, Value)>, by_token: bool) -> Value {
        let (url, _) = stub_log(answers);
        let client = RomMClient::new(&url, Some(json!({"mode": "none"})), true, None).unwrap();
        permissions_from(&client, by_token).unwrap()
    }

    fn row<'a>(answer: &'a Value, scope: &str) -> &'a Value {
        answer["permissions"]
            .as_array()
            .unwrap()
            .iter()
            .find(|row| row["scope"] == json!(scope))
            .unwrap()
    }

    fn token(id: i64, device: Value, scopes: &[&str]) -> Value {
        json!({"id": id, "device_id": device, "scopes": scopes})
    }

    #[test]
    fn a_paired_token_is_the_newest_of_its_device() {
        let me = json!({"oauth_scopes": ["me.read", "roms.read", "roms.write"]});
        let tokens = json!([
            token(3, json!("dev-1"), &["me.read"]),
            token(8, json!("dev-1"), &["me.read", "roms.read", "tasks.run"]),
        ]);
        let answer = ask(vec![(200, me), (200, tokens)], true);

        assert_eq!(answer["known"], json!(true));
        assert_eq!(
            answer["permissions"].as_array().unwrap().len(),
            REQUESTED_SCOPES.len()
        );
        assert_eq!(row(&answer, "roms.read")["granted"], json!(true));
        // Pairing again would add this one.
        assert_eq!(row(&answer, "roms.write")["granted"], json!(false));
        assert_eq!(row(&answer, "roms.write")["account_has"], json!(true));
        // The token kept a scope that its account has since lost.
        assert_eq!(row(&answer, "tasks.run")["granted"], json!(false));
        assert_eq!(row(&answer, "tasks.run")["account_has"], json!(false));
    }

    #[test]
    fn a_hand_made_token_is_known_only_when_it_can_be_told_apart() {
        let me = json!({"oauth_scopes": ["me.read", "roms.read"]});
        let paired = token(9, json!("dev-1"), &["me.read", "roms.read"]);
        let one = json!([token(1, Value::Null, &["me.read"]), paired]);
        let answer = ask(vec![(200, me.clone()), (200, one)], true);
        assert_eq!(row(&answer, "roms.read")["granted"], json!(false));

        let two = json!([
            token(1, Value::Null, &["me.read"]),
            token(2, Value::Null, &["me.read", "roms.read"]),
        ]);
        let answer = ask(vec![(200, me), (200, two)], true);
        assert_eq!(answer["known"], json!(false));
    }

    #[test]
    fn a_password_has_what_its_account_has() {
        let me = json!({"oauth_scopes": ["me.read"]});
        let answer = ask(vec![(200, me)], false);
        assert_eq!(row(&answer, "me.read")["granted"], json!(true));
        assert_eq!(row(&answer, "roms.read")["account_has"], json!(false));
    }

    #[test]
    fn a_token_that_cannot_read_its_profile_is_unknown() {
        let answer = ask(vec![(403, json!({"detail": "Forbidden"}))], true);
        assert_eq!(answer["known"], json!(false));
    }
}
