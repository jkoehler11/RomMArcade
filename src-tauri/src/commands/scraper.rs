//! Whether RomM can get games' videos from ScreenScraper, for the note in
//! Settings, Kiosk.  A scan that finds none says nothing about why.

use std::sync::Arc;
use std::time::Duration;

use serde_json::{json, Value};

use super::core::{active_client, CommandError, CoreState};
use super::emulation::away;
use crate::domain::romm::RomMClient;

/// RomM asks ScreenScraper itself before it answers the last question.
const ASKING: Duration = Duration::from_secs(20);

/// Empty when RomM doesn't say: it's too old, or it didn't answer.
fn state(client: &RomMClient) -> &'static str {
    let Ok(beat) = client.heartbeat() else {
        return "";
    };
    let source = |name: &str| beat["METADATA_SOURCES"][name].as_bool();
    match source("SS_API_ENABLED") {
        None => return "",
        Some(false) => return "off",
        Some(true) => {}
    }
    // A RomM built from source has none, and ScreenScraper refuses it.
    if source("SS_DEV_CREDENTIALS_SET") == Some(false) {
        return "credentials";
    }
    let path = "/api/heartbeat/metadata/ss";
    match client.json("GET", path, &[], None, Some(ASKING)) {
        Ok(Value::Bool(true)) => "ok",
        Ok(Value::Bool(false)) => "unreachable",
        _ => "",
    }
}

/// `GET /api/screenscraper`.
#[tauri::command]
pub async fn core_screenscraper(
    core: tauri::State<'_, Arc<CoreState>>,
) -> Result<Value, CommandError> {
    away(core, |core| {
        let client = active_client(core.status.config()).ok();
        Ok(json!({"state": client.as_ref().map_or("", state)}))
    })
    .await
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::commands::core::tests::{core_for, temp_dir};
    use std::io::{BufRead, BufReader, Write};
    use std::net::TcpListener;

    /// What the note says for a RomM with these sources and this probe answer.
    fn told(sources: Value, probe: &'static str) -> &'static str {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("http://{}", listener.local_addr().unwrap());
        std::thread::spawn(move || {
            for stream in listener.incoming() {
                let mut stream = stream.unwrap();
                let mut lines = BufReader::new(stream.try_clone().unwrap()).lines();
                let first = lines.next().unwrap().unwrap();
                while lines.next().is_some_and(|line| !line.unwrap().is_empty()) {}
                let (status, body) = match first.split(' ').nth(1).unwrap() {
                    "/api/heartbeat" => (200, json!({"METADATA_SOURCES": sources}).to_string()),
                    "/api/heartbeat/metadata/ss" if !probe.is_empty() => (200, probe.to_string()),
                    _ => (404, "{}".to_string()),
                };
                let length = body.len();
                let _ = write!(
                    stream,
                    "HTTP/1.1 {status} X\r\nContent-Type: application/json\r\nContent-Length: {length}\r\nConnection: close\r\n\r\n{body}"
                );
            }
        });
        let core = core_for(&temp_dir("scraper"), &url);
        state(&active_client(core.status.config()).unwrap())
    }

    #[test]
    fn says_what_keeps_romm_from_screenscraper() {
        let set = json!({"SS_API_ENABLED": true, "SS_DEV_CREDENTIALS_SET": true});
        assert_eq!(told(set.clone(), "true"), "ok");
        assert_eq!(told(set.clone(), "false"), "unreachable");
        // No such question in this RomM.
        assert_eq!(told(set, ""), "");
        assert_eq!(told(json!({"SS_API_ENABLED": false}), "false"), "off");
        let bare = json!({"SS_API_ENABLED": true, "SS_DEV_CREDENTIALS_SET": false});
        assert_eq!(told(bare, "false"), "credentials");
        // An older RomM doesn't list its credentials; one before that, nothing.
        assert_eq!(
            told(json!({"SS_API_ENABLED": true}), "false"),
            "unreachable"
        );
        assert_eq!(told(json!({}), "false"), "");
    }
}
