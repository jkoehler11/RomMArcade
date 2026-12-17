//! Media proxy primitives: the pieces the local service uses to fetch covers,
//! screenshots, manuals and audio from RomM while keeping tokens out of the
//! page.  The route-level handlers build on these helpers.

use std::io::Read;
use std::time::Duration;

use serde_json::Value;

use crate::domain::romm::{RomMClient, RomMError};

pub const ASSET_PREFIX: &str = "/assets/romm/";
pub const MEDIA_TIMEOUT_SECS: u64 = 120;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct MediaResponse {
    pub status: u16,
    pub content_type: String,
    pub body: Vec<u8>,
    pub content_length: Option<u64>,
    pub content_range: Option<String>,
}

/// The scraped screenshot asset paths a game owns.  RomM's
/// `merged_screenshots` is a union: strings or dicts with `path`.
pub fn screenshot_asset_paths(rom: &Value) -> Vec<String> {
    let mut paths: Vec<String> = Vec::new();
    for key in ["merged_screenshots", "screenshots"] {
        let Some(items) = rom.get(key).and_then(Value::as_array) else {
            continue;
        };
        for item in items {
            let path = match item {
                Value::String(text) => Some(text.clone()),
                Value::Object(map) => map.get("path").and_then(Value::as_str).map(str::to_string),
                _ => None,
            };
            if let Some(path) = path.filter(|value| !value.is_empty()) {
                if !paths.contains(&path) {
                    paths.push(path);
                }
            }
        }
    }
    paths
}

/// Whether a query-string asset path is a RomM media asset under
/// `/assets/romm/` with no traversal.  The route handler then checks the path
/// is in this game's own media list.
pub fn is_media_asset_path(path: &str) -> bool {
    path.starts_with(ASSET_PREFIX) && !path.contains("..") && !path.contains('\\')
}

/// Turn a RomM cover/manual path into the absolute asset URL the proxy asks
/// for, preserving query separators and spaces the way RomM writes them (a
/// raw `urlsplit` would drop a `?` or spaces in an asset version query).
pub fn asset_request_path(path: &str) -> String {
    if path.starts_with('/') {
        path.to_string()
    } else {
        format!("{ASSET_PREFIX}{}", path.trim_start_matches('/'))
    }
}

/// Sniff common media magic bytes so a mislabelled response still paints; a
/// strict browser with `nosniff` will not decode JPEG bytes served as PNG.
pub fn sniff_content_type(bytes: &[u8], fallback: &str) -> String {
    if bytes.starts_with(b"\x89PNG\r\n\x1a\n") {
        return "image/png".to_string();
    }
    if bytes.starts_with(&[0xFF, 0xD8, 0xFF]) {
        return "image/jpeg".to_string();
    }
    if bytes.starts_with(b"GIF87a") || bytes.starts_with(b"GIF89a") {
        return "image/gif".to_string();
    }
    if bytes.len() >= 12 && &bytes[..4] == b"RIFF" && &bytes[8..12] == b"WEBP" {
        return "image/webp".to_string();
    }
    if bytes.starts_with(b"%PDF-") {
        return "application/pdf".to_string();
    }
    if bytes.starts_with(b"fLaC") {
        return "audio/flac".to_string();
    }
    if bytes.starts_with(b"OggS") {
        return "audio/ogg".to_string();
    }
    if bytes.starts_with(b"ID3") {
        return "audio/mpeg".to_string();
    }
    let head = String::from_utf8_lossy(&bytes[..bytes.len().min(256)])
        .trim_start()
        .to_lowercase();
    if head.starts_with("<svg") || head.starts_with("<?xml") {
        return "image/svg+xml".to_string();
    }
    if head.starts_with("<!doctype html") || head.starts_with("<html") {
        return "text/html".to_string();
    }
    fallback.to_string()
}

/// Fetch a RomM asset or media document through the authenticated client,
/// honouring an optional `Range` header (covers, manuals, audio).
pub fn fetch_media(
    client: &RomMClient,
    path: &str,
    range: Option<&str>,
) -> Result<MediaResponse, RomMError> {
    let headers: Vec<(String, String)> = match range {
        Some(value) if !value.trim().is_empty() => {
            vec![("Range".to_string(), value.trim().to_string())]
        }
        _ => Vec::new(),
    };
    let mut response = client.open(
        path,
        &[],
        Some(Duration::from_secs(MEDIA_TIMEOUT_SECS)),
        &headers,
    )?;
    let status = response.status().as_u16();
    let header = |name: &str| -> Option<String> {
        response
            .headers()
            .get(name)
            .and_then(|value| value.to_str().ok())
            .map(str::to_string)
    };
    let fallback_type = header("content-type").unwrap_or_default();
    let content_length =
        header("content-length").and_then(|value| value.trim().parse::<u64>().ok());
    let content_range = header("content-range");
    let mut body = Vec::new();
    response
        .read_to_end(&mut body)
        .map_err(|error| RomMError::new(error.to_string(), 0, Value::Null, "offline"))?;
    Ok(MediaResponse {
        status,
        content_type: sniff_content_type(&body, &fallback_type),
        body,
        content_length,
        content_range,
    })
}

/// Fetch a game's scraped manual or provider asset through the allowlisted
/// asset path, never an arbitrary URL.
pub fn fetch_asset(
    client: &RomMClient,
    path: &str,
    allowed_paths: &[String],
    range: Option<&str>,
) -> Result<MediaResponse, MediaError> {
    if !is_media_asset_path(path) {
        return Err(MediaError::BadRequest(
            "That URL is not a RomM media asset.".to_string(),
        ));
    }
    if !allowed_paths.iter().any(|allowed| allowed == path) {
        return Err(MediaError::NotFound(
            "That media asset is not part of this game.".to_string(),
        ));
    }
    fetch_media(client, &asset_request_path(path), range).map_err(MediaError::RomM)
}

#[derive(Debug)]
pub enum MediaError {
    BadRequest(String),
    NotFound(String),
    RomM(RomMError),
}

impl std::fmt::Display for MediaError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            MediaError::BadRequest(message)
            | MediaError::NotFound(message)
            | MediaError::RomM(RomMError { message, .. }) => formatter.write_str(message),
        }
    }
}

impl MediaError {
    pub fn status(&self) -> u16 {
        match self {
            MediaError::BadRequest(_) => 400,
            MediaError::NotFound(_) => 404,
            MediaError::RomM(error) => {
                if error.status > 0 {
                    error.status
                } else {
                    502
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use std::io::Write;
    use std::net::TcpListener;
    use std::sync::{Arc, Mutex};
    use std::thread;

    fn stub_png() -> Vec<u8> {
        let mut bytes = b"\x89PNG\r\n\x1a\n".to_vec();
        bytes.extend_from_slice(&[0u8; 16]);
        bytes
    }

    #[test]
    fn screenshot_paths_accept_strings_and_dicts() {
        let rom = json!({
            "merged_screenshots": [
                "/assets/romm/resources/shots/a.png",
                {"path": "/assets/romm/resources/shots/b.jpg"},
                {"path": "/assets/romm/resources/shots/a.png"}
            ],
            "screenshots": ["/assets/romm/resources/shots/c.png"]
        });
        let paths = screenshot_asset_paths(&rom);
        assert_eq!(
            paths,
            vec![
                "/assets/romm/resources/shots/a.png".to_string(),
                "/assets/romm/resources/shots/b.jpg".to_string(),
                "/assets/romm/resources/shots/c.png".to_string()
            ]
        );
    }

    #[test]
    fn asset_paths_must_be_under_the_romm_asset_root_without_traversal() {
        assert!(is_media_asset_path("/assets/romm/resources/manual.pdf"));
        assert!(!is_media_asset_path("https://evil.example/x.png"));
        assert!(!is_media_asset_path("/assets/romm/../secret"));
        assert_eq!(
            asset_request_path("resources/dreamcast/manual.pdf"),
            "/assets/romm/resources/dreamcast/manual.pdf"
        );
    }

    #[test]
    fn content_type_is_sniffed_from_magic_bytes() {
        assert_eq!(sniff_content_type(&stub_png(), "image/png"), "image/png");
        assert_eq!(
            sniff_content_type(&[0xFF, 0xD8, 0xFF, 0xE0, 0x00], "image/png"),
            "image/jpeg"
        );
        assert_eq!(
            sniff_content_type(b"%PDF-1.6\n", "application/octet-stream"),
            "application/pdf"
        );
        assert_eq!(
            sniff_content_type(b"<!DOCTYPE html><html>", "text/plain"),
            "text/html"
        );
    }

    #[test]
    fn fetch_media_forwards_range_and_returns_206_with_content_range() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let seen_headers: Arc<Mutex<Vec<String>>> = Arc::new(Mutex::new(Vec::new()));
        let seen = seen_headers.clone();
        let body = stub_png();
        let payload = body.clone();
        thread::spawn(move || {
            for stream in listener.incoming() {
                let Ok(mut stream) = stream else { continue };
                let mut buffer = Vec::new();
                let mut chunk = [0u8; 4096];
                loop {
                    let read = stream.read(&mut chunk).unwrap_or(0);
                    if read == 0 {
                        break;
                    }
                    buffer.extend_from_slice(&chunk[..read]);
                    if buffer.windows(4).any(|window| window == b"\r\n\r\n") {
                        break;
                    }
                }
                let head = String::from_utf8_lossy(&buffer).to_string();
                seen.lock().unwrap().push(head.clone());
                let range = head
                    .lines()
                    .find_map(|line| {
                        let (name, value) = line.split_once(':')?;
                        if name.eq_ignore_ascii_case("range") {
                            Some(value.trim().to_string())
                        } else {
                            None
                        }
                    })
                    .unwrap_or_default();
                let response = if range == "bytes=4-" {
                    format!(
                        "HTTP/1.1 206 Partial Content\r\nContent-Type: image/png\r\nContent-Range: bytes 4-{}/{}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                        payload.len() - 1,
                        payload.len(),
                        payload.len() - 4
                    )
                } else {
                    format!(
                        "HTTP/1.1 200 OK\r\nContent-Type: image/png\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                        payload.len()
                    )
                };
                let _ = stream.write_all(response.as_bytes());
                if range == "bytes=4-" {
                    let _ = stream.write_all(&payload[4..]);
                } else {
                    let _ = stream.write_all(&payload);
                }
            }
        });
        let client = RomMClient::new(
            &format!("http://127.0.0.1:{port}"),
            Some(json!({"mode": "none"})),
            true,
            None,
        )
        .unwrap();
        let full = fetch_media(&client, "/assets/romm/resources/cover.png", None).unwrap();
        assert_eq!(full.status, 200);
        assert_eq!(full.content_type, "image/png");
        assert_eq!(full.body, stub_png());
        let part = fetch_media(
            &client,
            "/assets/romm/resources/cover.png",
            Some("bytes=4-"),
        )
        .unwrap();
        assert_eq!(part.status, 206);
        assert_eq!(part.content_range.as_deref(), Some("bytes 4-23/24"));
        assert_eq!(part.content_type, "image/png");
        let headers = seen_headers.lock().unwrap();
        assert!(headers
            .iter()
            .any(|head| head.to_lowercase().contains("range: bytes=4-")));
    }

    #[test]
    fn fetch_asset_rejects_paths_outside_the_game_media_list() {
        let client = RomMClient::new(
            "http://127.0.0.1:1",
            Some(json!({"mode": "none"})),
            true,
            None,
        )
        .unwrap();
        let allowed = vec!["/assets/romm/resources/game/shot.png".to_string()];
        let bad = fetch_asset(&client, "https://x/y.png", &allowed, None);
        assert!(matches!(bad, Err(MediaError::BadRequest(_))));
        let missing = fetch_asset(&client, "/assets/romm/resources/other.png", &allowed, None);
        assert!(matches!(missing, Err(MediaError::NotFound(_))));
        assert_eq!(missing.unwrap_err().status(), 404);
    }
}
