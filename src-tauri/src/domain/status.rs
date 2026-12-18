//! Status facts ported from `rommarcade/server.py`: server reachability and
//! the base `/api/status` fields the Rust shell owns.  Kiosk, emulation and
//! game-session facts stay in Python until Phase 6.

use std::fs;
use std::io::Write;
use std::path::Path;
use std::sync::Mutex;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use serde_json::{json, Value};

use crate::domain::config::{truthy, ConfigError, ConfigStore};
use crate::domain::romm::{RomMClient, RomMError};

pub const REACHABILITY_TTL_SECS: f64 = 20.0;
pub const PROBE_TIMEOUT_SECS: f64 = 8.0;
pub const PRODUCT_TAGLINE: &str = "Your RomM library, in an arcade shell.";
pub const ROM_UPLOAD_LIMIT: i64 = 512 * 1024 * 1024 * 1024;
const CAUSES: [&str; 5] = [
    "offline",
    "not_configured",
    "auth",
    "unavailable",
    "server_error",
];

fn now() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|duration| duration.as_secs_f64())
        .unwrap_or(0.0)
}

/// Map a RomM client failure into the shared cause vocabulary the UI words
/// its failures from (`search.cause_of`).
pub fn cause_of(error: &RomMError) -> &'static str {
    if CAUSES.contains(&error.kind.as_str()) {
        return match error.kind.as_str() {
            "offline" => "offline",
            "not_configured" => "not_configured",
            "auth" => "auth",
            "unavailable" => "unavailable",
            _ => "server_error",
        };
    }
    match error.status {
        401 | 403 => "auth",
        404 | 409 => "unavailable",
        code if code >= 500 => "server_error",
        _ => "server_error",
    }
}

fn cause_of_config(error: &ConfigError) -> &'static str {
    let _ = error;
    "not_configured"
}

/// The persistent device identifier, read or created once with 0600 mode,
/// like `App._load_device_identifier`.
pub fn load_device_identifier(data_dir: &Path) -> String {
    let path = data_dir.join("device_identifier");
    if let Ok(text) = fs::read_to_string(&path) {
        let value = text.trim().to_string();
        if !value.is_empty() {
            return value;
        }
    }
    let value = format!("rommarcade-{}", uuid::Uuid::new_v4().simple());
    if let Some(parent) = path.parent() {
        let _ = fs::create_dir_all(parent);
    }
    if let Ok(mut handle) = fs::File::create(&path) {
        let _ = handle.write_all(format!("{value}\n").as_bytes());
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let _ = fs::set_permissions(&path, fs::Permissions::from_mode(0o600));
        }
    }
    value
}

struct Reachability {
    at: f64,
    server_id: String,
    payload: Value,
}

pub struct StatusService {
    config: ConfigStore,
    reachability: Mutex<Option<Reachability>>,
}

impl StatusService {
    pub fn new(config: ConfigStore) -> Self {
        StatusService {
            config,
            reachability: Mutex::new(None),
        }
    }

    pub fn config(&self) -> &ConfigStore {
        &self.config
    }

    /// The same payload as `App.server_status(fresh=...)`: a successful probe
    /// is cached for 20 seconds per server profile; a failure is never cached.
    pub fn server_status(&self, fresh: bool) -> Value {
        let Some(server) = self.config.active_server() else {
            return json!({"configured": false});
        };
        let server_id = server
            .get("id")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string();
        if !fresh {
            if let Some(cache) = self
                .reachability
                .lock()
                .unwrap_or_else(|poisoned| poisoned.into_inner())
                .as_ref()
            {
                if cache.server_id == server_id && now() - cache.at < REACHABILITY_TTL_SECS {
                    return cache.payload.clone();
                }
            }
        }
        let mut info = json!({
            "configured": true,
            "id": server.get("id").cloned().unwrap_or(Value::Null),
            "name": server.get("name").and_then(Value::as_str).unwrap_or(""),
            "url": server.get("url").cloned().unwrap_or(Value::Null),
            "reachable": false,
            "version": "",
            "user": Value::Null,
            "platforms": Value::Null,
            "error": "",
            "error_code": 0,
            "cause": "",
        });
        let url = server.get("url").and_then(Value::as_str).unwrap_or("");
        let auth = server.get("auth").cloned();
        let tls_verify = server.get("tls_verify").map(truthy).unwrap_or(true);
        let client = RomMClient::new(
            url,
            auth,
            tls_verify,
            Some(Duration::from_secs_f64(PROBE_TIMEOUT_SECS)),
        );
        match client {
            Ok(client) => match client.probe() {
                Ok(probe) => {
                    info["reachable"] = json!(true);
                    info["version"] = probe.get("version").cloned().unwrap_or(json!(""));
                    info["user"] = probe.get("user").cloned().unwrap_or(Value::Null);
                    info["platforms"] = probe.get("platforms").cloned().unwrap_or(Value::Null);
                }
                Err(error) => {
                    info["error"] = json!(error.message);
                    info["error_code"] = json!(error.status);
                    info["cause"] = json!(cause_of(&error));
                }
            },
            Err(error) => {
                info["error"] = json!(error.0);
                info["cause"] = json!(cause_of_config(&error));
            }
        }
        if info["reachable"] == json!(true) {
            let mut slot = self
                .reachability
                .lock()
                .unwrap_or_else(|poisoned| poisoned.into_inner());
            *slot = Some(Reachability {
                at: now(),
                server_id,
                payload: info.clone(),
            });
        } else {
            *self
                .reachability
                .lock()
                .unwrap_or_else(|poisoned| poisoned.into_inner()) = None;
        }
        info
    }

    /// The base `/api/status` fields this phase owns.  Fields that depend on
    /// emulation, kiosk or the shell are merged by the caller.
    pub fn status_base(&self, version: &str, build: &str, runtime: &str) -> Value {
        let data_dir = crate::domain::paths::data_dir();
        let config = self.config.get();
        let web_port = config
            .get("web")
            .and_then(|web| web.get("port"))
            .and_then(Value::as_i64)
            .unwrap_or(8790);
        json!({
            "product": "RomMArcade",
            "version": version,
            "build": build,
            "runtime": runtime,
            "data_dir": data_dir.to_string_lossy(),
            "tagline": PRODUCT_TAGLINE,
            "rom_upload_limit": ROM_UPLOAD_LIMIT,
            "configured": self.config.active_server().is_some(),
            "server": self.server_status(false),
            "web_port": web_port,
            "device_identifier": load_device_identifier(&data_dir),
        })
    }

    /// `/api/config` GET: the masked config with the server status beside it.
    pub fn config_payload(&self, fresh: bool) -> Value {
        json!({
            "config": self.config.masked(),
            "status": self.server_status(fresh),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::domain::config::ConfigStore;
    use std::io::{Read, Write};
    use std::net::TcpListener;
    use std::path::PathBuf;
    use std::sync::atomic::{AtomicUsize, Ordering};
    use std::sync::Arc;
    use std::thread;

    fn temp_dir(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "rommarcade-status-test-{name}-{}-{}",
            std::process::id(),
            uuid::Uuid::new_v4().simple()
        ));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn stub(responses: Vec<(u16, String)>) -> (String, Arc<AtomicUsize>) {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let hits = Arc::new(AtomicUsize::new(0));
        let counter = hits.clone();
        let queue = Arc::new(Mutex::new(responses));
        thread::spawn(move || {
            for stream in listener.incoming() {
                let Ok(mut stream) = stream else { continue };
                let mut buffer = [0u8; 8192];
                let _ = stream.read(&mut buffer);
                counter.fetch_add(1, Ordering::SeqCst);
                let (status, body) = {
                    let mut queue = queue.lock().unwrap();
                    if queue.is_empty() {
                        (404, "{}".to_string())
                    } else {
                        queue.remove(0)
                    }
                };
                let reason = if status == 200 { "OK" } else { "Status" };
                let response = format!(
                    "HTTP/1.1 {status} {reason}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
                    body.len()
                );
                let _ = stream.write_all(response.as_bytes());
            }
        });
        (format!("http://127.0.0.1:{port}"), hits)
    }

    fn store(dir: &Path, server: Option<(&str, Value)>) -> ConfigStore {
        let path = dir.join("config.json");
        let store = ConfigStore::new(Some(path));
        if let Some((url, auth)) = server {
            store
                .add_server(url, Some(&auth), "Test", true, Some("srv1"))
                .unwrap();
        }
        store
    }

    #[test]
    fn an_unconfigured_machine_reports_only_configured_false() {
        let dir = temp_dir("unconfigured");
        let service = StatusService::new(store(&dir, None));
        assert_eq!(service.server_status(true), json!({"configured": false}));
        let base = service.status_base("0.21.20", "", "tauri");
        assert_eq!(base["configured"], json!(false));
        assert_eq!(base["product"], json!("RomMArcade"));
        assert_eq!(base["web_port"], json!(8790));
        assert!(base["device_identifier"]
            .as_str()
            .unwrap()
            .starts_with("rommarcade-"));
    }

    #[test]
    fn a_reachable_server_reports_version_user_and_platforms_and_caches() {
        let health = json!({
            "SYSTEM": {"VERSION": "5.4.0"},
        })
        .to_string();
        let me = json!({"id": 1, "username": "james", "role": {"name": "admin"}}).to_string();
        let platforms = json!([{"id": 1}, {"id": 2}]).to_string();
        // Order: heartbeat, me, platforms.
        let (url, hits) = stub(vec![
            (200, health.clone()),
            (200, me.clone()),
            (200, platforms.clone()),
            (200, health),
            (200, me),
            (200, platforms),
        ]);
        let dir = temp_dir("reachable");
        let service = StatusService::new(store(
            &dir,
            Some((&url, json!({"mode": "token", "token": "rmm_secret"}))),
        ));
        let status = service.server_status(true);
        assert_eq!(status["reachable"], json!(true));
        assert_eq!(status["version"], json!("5.4.0"));
        assert_eq!(status["user"]["username"], json!("james"));
        assert_eq!(status["platforms"], json!(2));
        assert_eq!(status["error"], json!(""));
        assert_eq!(status["cause"], json!(""));
        let before = hits.load(Ordering::SeqCst);
        let cached = service.server_status(false);
        assert_eq!(cached["reachable"], json!(true));
        assert_eq!(
            hits.load(Ordering::SeqCst),
            before,
            "a fresh successful probe must be cached for the TTL"
        );
        let fresh = service.server_status(true);
        assert_eq!(fresh["reachable"], json!(true));
        assert!(hits.load(Ordering::SeqCst) > before);
    }

    #[test]
    fn a_refused_token_maps_to_the_auth_cause_and_the_python_sentence() {
        let (url, _hits) = stub(vec![
            (401, r#"{"detail":"bad token"}"#.to_string()),
            (401, r#"{"detail":"bad token"}"#.to_string()),
        ]);
        let dir = temp_dir("auth");
        let service = StatusService::new(store(
            &dir,
            Some((&url, json!({"mode": "token", "token": "rmm_bad"}))),
        ));
        let status = service.server_status(true);
        assert_eq!(status["reachable"], json!(false));
        assert_eq!(status["error_code"], json!(401));
        assert_eq!(status["cause"], json!("auth"));
        assert_eq!(
            status["error"],
            json!("The RomM server refused those credentials.")
        );
    }

    #[test]
    fn an_unreachable_server_is_marked_offline_with_the_base_url() {
        let dir = temp_dir("offline");
        // Bind and drop a listener so the port is closed.
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        drop(listener);
        let url = format!("http://127.0.0.1:{port}");
        let service = StatusService::new(store(&dir, Some((&url, json!({"mode": "none"})))));
        let status = service.server_status(true);
        assert_eq!(status["configured"], json!(true));
        assert_eq!(status["reachable"], json!(false));
        assert_eq!(status["error_code"], json!(0));
        assert_eq!(status["cause"], json!("offline"));
        assert!(status["error"]
            .as_str()
            .unwrap()
            .contains("No RomM server answered at"));
    }

    #[test]
    fn config_payload_masks_the_token_and_carries_server_status() {
        let dir = temp_dir("config");
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        drop(listener);
        let url = format!("http://127.0.0.1:{port}");
        let service = StatusService::new(store(
            &dir,
            Some((&url, json!({"mode": "token", "token": "rmm_supersecret"}))),
        ));
        let payload = service.config_payload(true);
        assert_eq!(payload["status"]["configured"], json!(true));
        let token = payload["config"]["servers"][0]["auth"]["token"]
            .as_str()
            .unwrap()
            .to_string();
        assert_ne!(token, "rmm_supersecret");
        assert_eq!(
            payload["config"]["servers"][0]["auth"]["has_secret"],
            json!(true)
        );
    }

    #[test]
    fn the_device_identifier_is_created_once_with_private_permissions() {
        let dir = temp_dir("device");
        let first = load_device_identifier(&dir);
        let second = load_device_identifier(&dir);
        assert_eq!(first, second);
        assert!(first.starts_with("rommarcade-"));
        let contents = fs::read_to_string(dir.join("device_identifier")).unwrap();
        assert_eq!(contents.trim(), first);
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mode = fs::metadata(dir.join("device_identifier"))
                .unwrap()
                .permissions()
                .mode()
                & 0o777;
            assert_eq!(mode, 0o600);
        }
    }
}
