//! The phone's side of linking an arcade (#626), and the arcades it linked.
//!
//! The phone scans the arcade's QR code (`link::parse_link`), sends its RomM
//! address to the arcade (`link::send_server`), reads the waiting device from
//! RomM, and approves or denies it.  RomM refuses those three calls from a
//! device-bound token, which is what a phone signed in by device pairing
//! holds, so the page may pass the RomM username and password for them.  They
//! are used for those calls only and never saved.
//!
//! Each linked arcade is kept in `arcades.json` beside `config.json`: its
//! device identifier, the name given while linking, RomM's device id, the
//! server, the LAN address it was last seen at and when it was linked.  They
//! are the entries of the machine picker, with `selected` naming the one in
//! use ("" for this phone).

use std::path::PathBuf;
use std::sync::Arc;

use serde_json::{json, Value};

use crate::commands::core::{CommandError, CoreState};
use crate::domain::romm::{RomMClient, RomMError};
use crate::link::{parse_link, send_server};

/// What each scope lets the arcade do, in words for the confirm screen.
pub fn scope_words(scope: &str) -> &'static str {
    match scope {
        "me.read" => "See your RomM profile",
        "me.write" => "Change your RomM profile",
        "platforms.read" => "See your platforms",
        "platforms.write" => "Add and change platforms",
        "roms.read" => "Browse your games",
        "roms.write" => "Edit, upload and delete games",
        "roms.user.read" => "See your play data, notes and saves",
        "roms.user.write" => "Sync saves, states, notes and play data",
        "assets.read" => "Download saves and states",
        "assets.write" => "Upload saves and states",
        "firmware.read" => "Download BIOS files",
        "firmware.write" => "Upload and delete BIOS files",
        "devices.read" => "See your devices",
        "devices.write" => "Register itself as a device",
        "tasks.run" => "Run library scans",
        "collections.read" => "See your collections",
        "collections.write" => "Change your collections",
        "playlists.read" => "See your playlists",
        "playlists.write" => "Change your playlists",
        "users.read" => "See other users",
        "users.write" => "Manage users",
        "logs.read" => "Read server logs",
        _ => "Other access",
    }
}

fn store_path(core: &CoreState) -> PathBuf {
    core.status.config().path().with_file_name("arcades.json")
}

fn load(core: &CoreState) -> Value {
    let data = std::fs::read_to_string(store_path(core))
        .ok()
        .and_then(|text| serde_json::from_str::<Value>(&text).ok())
        .filter(Value::is_object)
        .unwrap_or_else(|| json!({}));
    json!({
        "arcades": data.get("arcades").filter(|value| value.is_array()).cloned().unwrap_or_else(|| json!([])),
        "selected": data.get("selected").and_then(Value::as_str).unwrap_or(""),
    })
}

fn save(core: &CoreState, data: &Value) -> Result<(), CommandError> {
    let path = store_path(core);
    let text = serde_json::to_string_pretty(data).unwrap_or_default();
    let temp = path.with_extension("json.tmp");
    std::fs::write(&temp, text)
        .and_then(|_| std::fs::rename(&temp, &path))
        .map_err(|error| CommandError::new(500, format!("Could not save the arcade: {error}")))
}

fn text(body: &Value, key: &str) -> String {
    body.get(key)
        .and_then(Value::as_str)
        .map(str::trim)
        .unwrap_or("")
        .to_string()
}

fn coded(status: u16, code: &str, message: impl Into<String>) -> CommandError {
    let mut error = CommandError::new(status, message);
    error.extra.insert("code".into(), json!(code));
    error
}

fn active_server(core: &CoreState) -> Result<Value, CommandError> {
    core.status
        .config()
        .active_server()
        .filter(|server| {
            server
                .get("url")
                .and_then(Value::as_str)
                .is_some_and(|url| !url.is_empty())
        })
        .ok_or_else(|| {
            coded(
                400,
                "not_signed_in",
                "Sign in to RomM on this phone first, then scan the arcade again.",
            )
        })
}

/// A RomM client for the approval calls: the phone's own sign-in, or the
/// username and password the page passed for these calls.
fn approver(core: &CoreState, body: &Value) -> Result<(RomMClient, String), CommandError> {
    let server = active_server(core)?;
    let url = server["url"].as_str().unwrap_or("").to_string();
    let (username, password) = (text(body, "username"), text(body, "password"));
    let auth = if !username.is_empty() && !password.is_empty() {
        json!({"mode": "password", "username": username, "password": password})
    } else {
        server
            .get("auth")
            .cloned()
            .unwrap_or_else(|| json!({"mode": "none"}))
    };
    let tls_verify = server
        .get("tls_verify")
        .map(crate::domain::config::truthy)
        .unwrap_or(true);
    let client =
        RomMClient::new(&url, Some(auth), tls_verify, None).map_err(CommandError::from_config)?;
    Ok((client, url))
}

/// Turn RomM's answers to the approval calls into what the page acts on.
fn approval_error(error: RomMError, password_given: bool) -> CommandError {
    let detail = match &error.detail {
        Value::Object(map) => map
            .get("detail")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string(),
        _ => String::new(),
    };
    match error.status {
        401 if password_given => coded(
            401,
            "bad_password",
            "RomM did not accept that username and password.",
        ),
        401 | 403 if detail.contains("device-bound") || !password_given => coded(
            403,
            "needs_password",
            "RomM asks for your password to approve a new device. It is used once and not saved.",
        ),
        404 => coded(
            404,
            "expired",
            "The arcade's code expired. Open its setup screen again.",
        ),
        410 => coded(
            410,
            "answered",
            format!("This arcade was already answered ({detail})."),
        ),
        _ => CommandError::from_romm(error),
    }
}

/// Scan: send this phone's RomM address to the arcade in the QR code.
pub fn send_payload(core: &CoreState, body: &Value) -> Result<Value, CommandError> {
    let target =
        parse_link(&text(body, "url")).map_err(|message| coded(400, "bad_code", message))?;
    let server = active_server(core)?;
    let url = server["url"].as_str().unwrap_or("");
    let answer = send_server(&target, url)?;
    let user_code = answer
        .get("user_code")
        .and_then(Value::as_str)
        .filter(|code| !code.is_empty())
        .ok_or_else(|| coded(502, "failed", "The arcade did not start pairing."))?;
    Ok(json!({
        "user_code": user_code,
        "server": url,
        "target": {"host": target.host, "name": target.name, "id": target.id},
    }))
}

/// What the arcade asks for, checked against the QR code's device id.
pub fn pending_payload(core: &CoreState, body: &Value) -> Result<Value, CommandError> {
    let password_given = !text(body, "password").is_empty();
    let (client, server) = approver(core, body)?;
    let user_code = text(body, "user_code");
    let pending = client
        .device_pending(&user_code)
        .map_err(|error| approval_error(error, password_given))?;
    let expected = text(body, "id");
    let seen = pending
        .get("client_device_identifier")
        .and_then(Value::as_str)
        .unwrap_or("");
    if !expected.is_empty() && seen != expected {
        return Err(coded(
            409,
            "mismatch",
            "RomM shows a different device for this code. Scan the arcade again.",
        ));
    }
    let list = |key: &str| -> Vec<String> {
        pending
            .get(key)
            .and_then(Value::as_array)
            .map(|items| {
                items
                    .iter()
                    .filter_map(Value::as_str)
                    .map(str::to_string)
                    .collect()
            })
            .unwrap_or_default()
    };
    let (requested, allowed) = (list("requested_scopes"), list("allowed_scopes"));
    let describe = |scopes: &[String]| -> Vec<Value> {
        scopes
            .iter()
            .map(|scope| json!({"scope": scope, "words": scope_words(scope)}))
            .collect()
    };
    let missing: Vec<String> = requested
        .iter()
        .filter(|scope| !allowed.contains(scope))
        .cloned()
        .collect();
    let user = client
        .me()
        .ok()
        .and_then(|me| {
            me.get("username")
                .and_then(Value::as_str)
                .map(str::to_string)
        })
        .unwrap_or_default();
    Ok(json!({
        "server": server,
        "user": user,
        "name": pending.get("name").cloned().unwrap_or(Value::Null),
        "platform": pending.get("platform").cloned().unwrap_or(Value::Null),
        "requested": describe(&requested),
        "allowed": describe(&allowed),
        "missing": describe(&missing),
    }))
}

/// Set up: approve the arcade and remember it.
pub fn approve_payload(core: &CoreState, body: &Value) -> Result<Value, CommandError> {
    let password_given = !text(body, "password").is_empty();
    let (client, server) = approver(core, body)?;
    let scopes: Vec<String> = body
        .get("scopes")
        .and_then(Value::as_array)
        .map(|items| {
            items
                .iter()
                .filter_map(Value::as_str)
                .map(str::to_string)
                .collect()
        })
        .unwrap_or_default();
    if scopes.is_empty() {
        return Err(coded(
            400,
            "no_scopes",
            "The arcade needs at least one permission.",
        ));
    }
    let target = body.get("target").cloned().unwrap_or_else(|| json!({}));
    let name = {
        let given = text(body, "name");
        if given.is_empty() {
            text(&target, "name")
        } else {
            given
        }
    };
    let answer = client
        .device_approve(&text(body, "user_code"), &scopes, &name)
        .map_err(|error| approval_error(error, password_given))?;
    let arcade = json!({
        "id": text(&target, "id"),
        "name": answer.get("device_name").and_then(Value::as_str).filter(|value| !value.is_empty()).unwrap_or(&name),
        "device_id": answer.get("device_id").cloned().unwrap_or(Value::Null),
        "server": server,
        "host": text(&target, "host"),
        "linked_at": crate::domain::config::now_utc_iso(),
    });
    let mut data = load(core);
    let list = data["arcades"].as_array_mut().expect("load gives a list");
    list.retain(|entry| entry.get("id") != arcade.get("id"));
    list.push(arcade.clone());
    save(core, &data)?;
    Ok(json!({"arcade": arcade}))
}

/// Cancel: tell RomM the arcade may not sign in.
pub fn deny_payload(core: &CoreState, body: &Value) -> Result<Value, CommandError> {
    let password_given = !text(body, "password").is_empty();
    let (client, _) = approver(core, body)?;
    client
        .device_deny(&text(body, "user_code"))
        .map_err(|error| approval_error(error, password_given))?;
    Ok(json!({"ok": true}))
}

pub fn list_payload(core: &CoreState) -> Value {
    load(core)
}

/// Choose the machine the app shows: "" for this phone, or an arcade's id.
pub fn select_payload(core: &CoreState, body: &Value) -> Result<Value, CommandError> {
    let id = text(body, "id");
    let mut data = load(core);
    let known = data["arcades"]
        .as_array()
        .is_some_and(|list| list.iter().any(|entry| entry["id"] == json!(id)));
    if !id.is_empty() && !known {
        return Err(CommandError::new(404, "That arcade is not linked."));
    }
    data["selected"] = json!(id);
    save(core, &data)?;
    Ok(data)
}

/// Forget a linked arcade on this phone (RomM's device list is unchanged).
pub fn forget_payload(core: &CoreState, body: &Value) -> Result<Value, CommandError> {
    let id = text(body, "id");
    let mut data = load(core);
    data["arcades"]
        .as_array_mut()
        .expect("load gives a list")
        .retain(|entry| entry["id"] != json!(id));
    if data["selected"] == json!(id) {
        data["selected"] = json!("");
    }
    save(core, &data)?;
    Ok(data)
}

// -- commands ----------------------------------------------------------------

macro_rules! body_command {
    ($name:ident, $payload:ident) => {
        #[tauri::command]
        pub async fn $name(
            core: tauri::State<'_, Arc<CoreState>>,
            body: Option<Value>,
        ) -> Result<Value, CommandError> {
            let core = core.inner().clone();
            let body = body.unwrap_or_else(|| json!({}));
            tauri::async_runtime::spawn_blocking(move || $payload(&core, &body))
                .await
                .map_err(|error| CommandError::new(500, error.to_string()))?
        }
    };
}

body_command!(core_arcade_send, send_payload);
body_command!(core_arcade_pending, pending_payload);
body_command!(core_arcade_approve, approve_payload);
body_command!(core_arcade_deny, deny_payload);
body_command!(core_arcade_select, select_payload);
body_command!(core_arcade_forget, forget_payload);

#[tauri::command]
pub fn core_arcades(core: tauri::State<'_, Arc<CoreState>>) -> Value {
    list_payload(&core)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::commands::core::tests::{core_for, stub_log};
    use crate::link::LinkService;
    use std::net::{IpAddr, Ipv4Addr};
    use std::time::Duration;

    fn tempdir() -> PathBuf {
        let mut bytes = [0u8; 8];
        getrandom::fill(&mut bytes).unwrap();
        let tag: String = bytes.iter().map(|byte| format!("{byte:02x}")).collect();
        let dir = std::env::temp_dir().join(format!("rommarcade-arcades-{tag}"));
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn pending_answer(id: &str) -> (u16, Value) {
        (
            200,
            json!({
                "client_device_identifier": id,
                "name": "cabinet",
                "client": "rommarcade",
                "platform": "linux",
                "requested_scopes": ["me.read", "roms.read", "tasks.run"],
                "allowed_scopes": ["me.read", "roms.read"],
                "expires_at": "2026-12-20T22:00:00Z",
            }),
        )
    }

    #[test]
    fn a_phone_links_an_arcade_end_to_end() {
        // One stub plays RomM for both: the arcade's init and the phone's calls.
        let (romm, seen) = stub_log(vec![(
            200,
            json!({"device_code": "dc1", "user_code": "WXYZ-1234", "expires_in": 600, "interval": 60}),
        )]);
        let arcade = Arc::new(core_for(&tempdir(), "http://127.0.0.1:9"));
        let service = LinkService::default();
        let opened = service
            .open_on(
                arcade.clone(),
                IpAddr::V4(Ipv4Addr::LOCALHOST),
                Duration::from_secs(60),
            )
            .unwrap();
        let phone = core_for(&tempdir(), &romm);
        let sent = send_payload(&phone, &json!({"url": opened["url"]})).unwrap();
        assert_eq!(sent["user_code"], json!("WXYZ-1234"));
        assert_eq!(sent["target"]["id"], json!(arcade.device_identifier));
        let id = arcade.device_identifier.clone();
        service.close();

        let (romm2, seen2) = stub_log(vec![
            pending_answer(&id),
            (200, json!({"username": "james"})),
            (
                200,
                json!({"device_id": "dev-9", "device_name": "Living room cabinet"}),
            ),
        ]);
        let phone = core_for(&tempdir(), &romm2);
        let pending =
            pending_payload(&phone, &json!({"user_code": "WXYZ-1234", "id": id})).unwrap();
        assert_eq!(pending["user"], json!("james"));
        assert_eq!(pending["missing"][0]["scope"], json!("tasks.run"));
        assert_eq!(pending["allowed"][1]["words"], json!("Browse your games"));
        let approved = approve_payload(
            &phone,
            &json!({
                "user_code": "WXYZ-1234",
                "scopes": ["me.read", "roms.read"],
                "name": "Living room cabinet",
                "target": sent["target"],
            }),
        )
        .unwrap();
        assert_eq!(approved["arcade"]["device_id"], json!("dev-9"));
        let log = seen2.lock().unwrap().clone();
        assert!(log[0].starts_with("GET /api/auth/device/pending/WXYZ-1234"));
        assert!(log[2].starts_with("POST /api/auth/device/approve"));
        assert!(log[2].contains("\"approved_scopes\":[\"me.read\",\"roms.read\"]"));
        assert!(log[2].contains("\"device_name\":\"Living room cabinet\""));
        let list = list_payload(&phone);
        assert_eq!(list["arcades"][0]["name"], json!("Living room cabinet"));
        assert_eq!(list["selected"], json!(""));
        assert!(seen.lock().unwrap()[0].starts_with("POST /api/auth/device/init"));
    }

    #[test]
    fn a_device_bound_token_asks_for_the_password() {
        let (romm, seen) = stub_log(vec![
            (
                403,
                json!({"detail": "A device-bound token can't answer pairing requests"}),
            ),
            pending_answer("arc-1"),
            (200, json!({"username": "james"})),
        ]);
        let phone = core_for(&tempdir(), &romm);
        let error = pending_payload(&phone, &json!({"user_code": "C", "id": "arc-1"})).unwrap_err();
        assert_eq!(error.extra["code"], json!("needs_password"));
        let again = pending_payload(
            &phone,
            &json!({"user_code": "C", "id": "arc-1", "username": "james", "password": "pw"}),
        )
        .unwrap();
        assert_eq!(again["user"], json!("james"));
        let _ = seen;
    }

    #[test]
    fn a_code_for_another_device_is_refused() {
        let (romm, _) = stub_log(vec![pending_answer("someone-else")]);
        let phone = core_for(&tempdir(), &romm);
        let error = pending_payload(&phone, &json!({"user_code": "C", "id": "arc-1"})).unwrap_err();
        assert_eq!(error.extra["code"], json!("mismatch"));
    }

    #[test]
    fn cancel_denies_in_romm() {
        let (romm, seen) = stub_log(vec![(200, Value::Null)]);
        let phone = core_for(&tempdir(), &romm);
        deny_payload(&phone, &json!({"user_code": "WXYZ"})).unwrap();
        assert!(seen.lock().unwrap()[0]
            .starts_with("POST /api/auth/device/deny {\"user_code\":\"WXYZ\"}"));
    }

    #[test]
    fn the_choice_of_machine_is_kept_and_forgetting_resets_it() {
        let phone = core_for(&tempdir(), "http://127.0.0.1:9");
        save(
            &phone,
            &json!({"arcades": [{"id": "a1", "name": "Cab"}], "selected": ""}),
        )
        .unwrap();
        assert!(select_payload(&phone, &json!({"id": "nope"})).is_err());
        select_payload(&phone, &json!({"id": "a1"})).unwrap();
        assert_eq!(list_payload(&phone)["selected"], json!("a1"));
        forget_payload(&phone, &json!({"id": "a1"})).unwrap();
        let list = list_payload(&phone);
        assert_eq!(list["selected"], json!(""));
        assert_eq!(list["arcades"], json!([]));
    }

    #[test]
    fn an_unreachable_arcade_says_what_to_check() {
        let phone = core_for(&tempdir(), "http://127.0.0.1:9");
        let url = crate::link::link_url("127.0.0.1:9", &"a".repeat(32), "Cab", "arc-1");
        let error = send_payload(&phone, &json!({"url": url})).unwrap_err();
        assert_eq!(error.extra["code"], json!("unreachable"));
        assert!(error.error.contains("same Wi-Fi"));
    }
}
