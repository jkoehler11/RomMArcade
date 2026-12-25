//! The RomM HTTP client, ported from `rommarcade/romm.py`.
//!
//! Same auth modes (token, HTTP Basic, or none), same URL normalisation and
//! query building, the same error sentences for an HTTP refusal, and the same
//! `kind` vocabulary (`offline`, `not_configured`) that `search.cause_of`
//! reads.  Timeouts default to 25 s, like the Python client.

use std::error::Error as StdError;
use std::fs::File;
use std::io::{Cursor, Read};
use std::time::Duration;

pub use reqwest::blocking::Response;
use reqwest::blocking::{Body, Client};
use reqwest::StatusCode;
use serde_json::{json, Value};

use crate::domain::config::{auth_headers, normalize_url, ConfigError};

pub const PRODUCT: &str = "RomMArcade";
pub const CLIENT_ID: &str = "rommarcade";
pub const USER_AGENT: &str = concat!("RomMArcade/", env!("CARGO_PKG_VERSION"));
pub const DEFAULT_TIMEOUT_SECS: u64 = 25;

pub const REQUESTED_SCOPES: [&str; 16] = [
    "me.read",
    "platforms.read",
    "platforms.write",
    "roms.read",
    "roms.write",
    "roms.user.read",
    "roms.user.write",
    "assets.read",
    "assets.write",
    "firmware.read",
    "firmware.write",
    "devices.read",
    "devices.write",
    "tasks.run",
    "collections.read",
    "collections.write",
];

#[derive(Clone, Debug, PartialEq)]
pub struct RomMError {
    pub message: String,
    pub status: u16,
    pub detail: Value,
    pub kind: String,
}

impl RomMError {
    pub fn new(message: impl Into<String>, status: u16, detail: Value, kind: &str) -> Self {
        RomMError {
            message: message.into(),
            status,
            detail,
            kind: kind.to_string(),
        }
    }

    pub fn auth_failed(&self) -> bool {
        self.status == 401 || self.status == 403
    }
}

impl std::fmt::Display for RomMError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.message)
    }
}

impl std::error::Error for RomMError {}

impl From<ConfigError> for RomMError {
    fn from(error: ConfigError) -> Self {
        RomMError::new(error.0, 0, Value::Null, "not_configured")
    }
}

/// Percent-encode like Python's `urllib.parse.quote(path, safe=...)`.
fn quote_path(path: &str) -> String {
    const ALWAYS_SAFE: &[u8] =
        b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-~";
    const SAFE: &str = "/:?&=%+@~!$,;'()*[]";
    let mut out = String::new();
    for byte in path.as_bytes() {
        if ALWAYS_SAFE.contains(byte) || SAFE.as_bytes().contains(byte) {
            out.push(*byte as char);
        } else {
            out.push_str(&format!("%{:02X}", byte));
        }
    }
    out
}

/// `urllib.parse.quote_plus(value, safe="")`.
fn quote_plus(value: &str) -> String {
    const ALWAYS_SAFE: &[u8] =
        b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-~";
    let mut out = String::new();
    for byte in value.as_bytes() {
        if *byte == b' ' {
            out.push('+');
        } else if ALWAYS_SAFE.contains(byte) {
            out.push(*byte as char);
        } else {
            out.push_str(&format!("%{:02X}", byte));
        }
    }
    out
}

/// Python `self.json(...) or {}`: falsy JSON answers collapse to an object.
fn or_empty_object(data: Value) -> Value {
    if crate::domain::config::truthy(&data) {
        data
    } else {
        json!({})
    }
}

/// `urllib.parse.quote(value)` with the default safe `'/'`: the RFC 5987
/// file name in a multipart upload's Content-Disposition.
fn quote_filename(value: &str) -> String {
    const ALWAYS_SAFE: &[u8] =
        b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-~";
    let mut out = String::new();
    for byte in value.as_bytes() {
        if ALWAYS_SAFE.contains(byte) || *byte == b'/' {
            out.push(*byte as char);
        } else {
            out.push_str(&format!("%{:02X}", byte));
        }
    }
    out
}

/// `urllib.parse.quote(value, safe="")`: encode a path segment completely.
pub fn quote_segment(value: &str) -> String {
    const SAFE: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-~";
    let mut out = String::new();
    for byte in value.as_bytes() {
        if SAFE.contains(byte) {
            out.push(*byte as char);
        } else {
            out.push_str(&format!("%{:02X}", byte));
        }
    }
    out
}

pub fn urlencode(params: &[(String, String)]) -> String {
    params
        .iter()
        .map(|(key, value)| format!("{}={}", quote_plus(key), quote_plus(value)))
        .collect::<Vec<_>>()
        .join("&")
}

/// Last-resort message from an HTTP status line, matching `HTTPError.reason`.
fn reason_for(status: StatusCode) -> String {
    status
        .canonical_reason()
        .map(|reason| reason.to_string())
        .unwrap_or_else(|| format!("HTTP {}", status.as_u16()))
}

fn describe_http_error(status: StatusCode, detail: &Value, raw_reason: &str) -> String {
    let mut message = String::new();
    if let Some(map) = detail.as_object() {
        if let Some(value) = map.get("detail").or_else(|| map.get("message")) {
            message = match value {
                Value::String(text) => text.clone(),
                other => other.to_string(),
            };
        }
    } else if let Value::String(text) = detail {
        message = text.clone();
    }
    if message.is_empty() {
        message = raw_reason.to_string();
    }
    match status.as_u16() {
        401 => "The RomM server refused those credentials.".to_string(),
        403 => "This RomM account is not allowed to do that.".to_string(),
        404 => "The RomM server has no such item.".to_string(),
        _ => message,
    }
}

/// `timeout` bounds each wait for the server, not the whole transfer.
fn build_client(timeout: Duration, tls_verify: bool) -> Result<Client, ConfigError> {
    super::tls::roots(Client::builder())
        .timeout(timeout)
        .danger_accept_invalid_certs(!tls_verify)
        .build()
        .map_err(|error| ConfigError(format!("Could not build the HTTP client: {error}")))
}

#[derive(Clone)]
pub struct RomMClient {
    pub base_url: String,
    pub auth: Value,
    pub timeout: Duration,
    client: Client,
    headers: Vec<(String, String)>,
    tls_verify: bool,
}

impl RomMClient {
    pub fn new(
        base_url: &str,
        auth: Option<Value>,
        tls_verify: bool,
        timeout: Option<Duration>,
    ) -> Result<RomMClient, ConfigError> {
        let base_url = normalize_url(base_url)?;
        let auth = auth.unwrap_or_else(|| json!({"mode": "none"}));
        let client = build_client(
            timeout.unwrap_or_else(|| Duration::from_secs(DEFAULT_TIMEOUT_SECS)),
            tls_verify,
        )?;
        let mut headers = vec![
            ("Accept".to_string(), "application/json".to_string()),
            ("User-Agent".to_string(), USER_AGENT.to_string()),
        ];
        headers.extend(auth_headers(&auth));
        Ok(RomMClient {
            base_url,
            auth,
            timeout: timeout.unwrap_or_else(|| Duration::from_secs(DEFAULT_TIMEOUT_SECS)),
            client,
            headers,
            tls_verify,
        })
    }

    pub fn url(&self, path: &str, params: &[(String, String)]) -> String {
        let path = if path.starts_with('/') {
            path.to_string()
        } else {
            format!("/{path}")
        };
        let mut url = format!("{}{}", self.base_url, quote_path(&path));
        if !params.is_empty() {
            let encoded = urlencode(params);
            if !encoded.is_empty() {
                url.push_str(if url.contains('?') { "&" } else { "?" });
                url.push_str(&encoded);
            }
        }
        url
    }

    fn map_transport_error(&self, error: reqwest::Error) -> RomMError {
        if error.is_timeout() {
            return RomMError::new(
                format!("The RomM server at {} timed out.", self.base_url),
                0,
                Value::Null,
                "offline",
            );
        }
        if error.is_builder() {
            return RomMError::new(
                format!("No RomM server answered at {} ({}).", self.base_url, error),
                0,
                Value::Null,
                "not_configured",
            );
        }
        // Connection refused, DNS failure, dropped socket: the server never
        // answered. Keep the cause short; the sentence is what the UI shows.
        let cause = error
            .source()
            .and_then(|source| source.source())
            .map(|source| source.to_string())
            .unwrap_or_else(|| error.to_string());
        RomMError::new(
            format!("No RomM server answered at {} ({}).", self.base_url, cause),
            0,
            Value::Null,
            "offline",
        )
    }

    fn send(
        &self,
        method: reqwest::Method,
        path: &str,
        params: &[(String, String)],
        body: Option<&Value>,
        timeout: Option<Duration>,
        extra_headers: &[(String, String)],
    ) -> Result<Response, RomMError> {
        let url = self.url(path, params);
        let mut request = self
            .client
            .request(method, &url)
            .header(reqwest::header::ACCEPT, "application/json")
            .header(reqwest::header::USER_AGENT, USER_AGENT);
        for (name, value) in &self.headers {
            if name.eq_ignore_ascii_case("authorization") {
                request = request.header(name.as_str(), value.as_str());
            }
        }
        for (name, value) in extra_headers {
            request = request.header(name.as_str(), value.as_str());
        }
        if let Some(body) = body {
            request = request
                .header(reqwest::header::CONTENT_TYPE, "application/json")
                .body(serde_json::to_vec(body).unwrap_or_default());
        }
        if let Some(timeout) = timeout {
            request = request.timeout(timeout);
        }
        let response = request
            .send()
            .map_err(|error| self.map_transport_error(error))?;
        let status = response.status();
        if status.is_success() {
            return Ok(response);
        }
        let reason = reason_for(status);
        let raw = response.text().unwrap_or_default();
        let detail: Value = if raw.trim().is_empty() {
            Value::Null
        } else {
            serde_json::from_str(&raw).unwrap_or(Value::Null)
        };
        let message = describe_http_error(status, &detail, &reason);
        Err(RomMError::new(message, status.as_u16(), detail, ""))
    }

    fn send_multipart(
        &self,
        method: reqwest::Method,
        path: &str,
        params: &[(String, String)],
        fields: &[(String, String)],
        timeout: Duration,
    ) -> Result<Value, RomMError> {
        let boundary = format!("RomMArcade{}", std::process::id());
        let mut body: Vec<u8> = Vec::new();
        for (name, value) in fields {
            body.extend_from_slice(
                format!(
                    "--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n"
                )
                .as_bytes(),
            );
        }
        body.extend_from_slice(format!("--{boundary}--\r\n").as_bytes());
        let url = self.url(path, params);
        let mut request = self
            .client
            .request(method, &url)
            .header(reqwest::header::ACCEPT, "application/json")
            .header(reqwest::header::USER_AGENT, USER_AGENT)
            .header(
                reqwest::header::CONTENT_TYPE,
                format!("multipart/form-data; boundary={boundary}"),
            )
            .body(body)
            .timeout(timeout);
        for (name, value) in &self.headers {
            if name.eq_ignore_ascii_case("authorization") {
                request = request.header(name.as_str(), value.as_str());
            }
        }
        let response = request
            .send()
            .map_err(|error| self.map_transport_error(error))?;
        let status = response.status();
        if !status.is_success() {
            let reason = reason_for(status);
            let raw = response.text().unwrap_or_default();
            let detail: Value = if raw.trim().is_empty() {
                Value::Null
            } else {
                serde_json::from_str(&raw).unwrap_or(Value::Null)
            };
            let message = describe_http_error(status, &detail, &reason);
            return Err(RomMError::new(message, status.as_u16(), detail, ""));
        }
        let raw = response
            .bytes()
            .map_err(|error| self.map_transport_error(error))?;
        if raw.is_empty() {
            return Ok(Value::Null);
        }
        serde_json::from_slice(&raw).map_err(|_| {
            RomMError::new(
                "The server answered with something that was not JSON.",
                0,
                Value::Null,
                "",
            )
        })
    }

    pub fn json(
        &self,
        method: &str,
        path: &str,
        params: &[(String, String)],
        body: Option<&Value>,
        timeout: Option<Duration>,
    ) -> Result<Value, RomMError> {
        let ok_method = reqwest::Method::from_bytes(method.as_bytes()).map_err(|error| {
            RomMError::new(
                format!("Invalid HTTP method {method}: {error}"),
                0,
                Value::Null,
                "not_configured",
            )
        })?;
        let response = self.send(ok_method, path, params, body, timeout, &[])?;
        let raw = response
            .bytes()
            .map_err(|error| self.map_transport_error(error))?;
        if raw.is_empty() {
            return Ok(Value::Null);
        }
        serde_json::from_slice(&raw).map_err(|_| {
            RomMError::new(
                "The server answered with something that was not JSON.",
                0,
                Value::Null,
                "",
            )
        })
    }

    /// Open a streaming response; the caller owns the body (media, content).
    pub fn open(
        &self,
        path: &str,
        params: &[(String, String)],
        timeout: Option<Duration>,
        headers: &[(String, String)],
    ) -> Result<Response, RomMError> {
        self.send(reqwest::Method::GET, path, params, None, timeout, headers)
    }

    /// Open a transfer of any length: `idle` is the longest silence allowed.
    /// A timeout set on the request itself would end the whole transfer.
    pub fn open_stream(
        &self,
        path: &str,
        idle: Duration,
        headers: &[(String, String)],
    ) -> Result<Response, RomMError> {
        let client = build_client(idle, self.tls_verify)?;
        RomMClient {
            client,
            ..self.clone()
        }
        .open(path, &[], None, headers)
    }

    // -- content streams --------------------------------------------------
    pub fn content_path(rom_id: i64, file_name: &str) -> String {
        format!("/api/roms/{rom_id}/content/{}", quote_segment(file_name))
    }

    pub fn firmware_path(firmware_id: i64, file_name: &str) -> String {
        format!(
            "/api/firmware/{firmware_id}/content/{}",
            quote_segment(file_name)
        )
    }

    /// Open a game file's bytes, optionally from an offset for a resumed
    /// `.part` (RomM honours Range with a 206).
    pub fn open_content(
        &self,
        rom_id: i64,
        file_name: &str,
        offset: u64,
        idle: Duration,
    ) -> Result<Response, RomMError> {
        let headers: Vec<(String, String)> = if offset > 0 {
            vec![("Range".to_string(), format!("bytes={offset}-"))]
        } else {
            Vec::new()
        };
        let path = Self::content_path(rom_id, file_name);
        self.open_stream(&path, idle, &headers)
    }

    pub fn open_firmware(&self, firmware_id: i64, file_name: &str) -> Result<Response, RomMError> {
        let path = Self::firmware_path(firmware_id, file_name);
        self.open_stream(&path, Duration::from_secs(90), &[])
    }

    /// `_multipart_upload`: one file part with the `X-Upload-Filename`
    /// header.
    fn send_multipart_file(
        &self,
        path: &str,
        params: &[(String, String)],
        field_name: &str,
        file_name: &str,
        content: &[u8],
        timeout: Duration,
    ) -> Result<Value, RomMError> {
        let boundary = format!("----rommarcade{}", uuid::Uuid::new_v4().simple());
        let ascii_name: String = file_name
            .chars()
            .map(|ch| if ch.is_ascii() { ch } else { '?' })
            .collect::<String>()
            .replace('"', "_");
        let quoted = quote_filename(file_name);
        let raw_part = if field_name.is_empty() {
            if ascii_name.is_empty() {
                "file"
            } else {
                ascii_name.as_str()
            }
        } else {
            field_name
        };
        let part_name = raw_part.replace('"', "_");
        let mut body: Vec<u8> = Vec::new();
        let head = format!(
            "--{boundary}\r\nContent-Disposition: form-data; name=\"{part_name}\"; filename=\"{ascii_name}\"; filename*=UTF-8''{quoted}\r\nContent-Type: application/octet-stream\r\n\r\n"
        );
        body.extend_from_slice(head.as_bytes());
        body.extend_from_slice(content);
        body.extend_from_slice(format!("\r\n--{boundary}--\r\n").as_bytes());
        self.post_form(path, params, &boundary, body, file_name, timeout)
    }

    /// Send one finished multipart body; the answer is still to be read.
    fn send_form(
        &self,
        path: &str,
        params: &[(String, String)],
        boundary: &str,
        body: Vec<u8>,
        file_name: Option<&str>,
        timeout: Option<Duration>,
    ) -> Result<Response, RomMError> {
        let url = self.url(path, params);
        let mut request = self
            .client
            .request(reqwest::Method::POST, &url)
            .header(reqwest::header::ACCEPT, "application/json")
            .header(reqwest::header::USER_AGENT, USER_AGENT)
            .header(
                reqwest::header::CONTENT_TYPE,
                format!("multipart/form-data; boundary={boundary}"),
            )
            .body(body);
        if let Some(timeout) = timeout {
            request = request.timeout(timeout);
        }
        // A header cannot carry every name; the part itself always does.
        if let Some(Ok(name)) = file_name.map(reqwest::header::HeaderValue::from_str) {
            request = request.header("X-Upload-Filename", name);
        }
        for (name, value) in &self.headers {
            if name.eq_ignore_ascii_case("authorization") {
                request = request.header(name.as_str(), value.as_str());
            }
        }
        let response = request
            .send()
            .map_err(|error| self.map_transport_error(error))?;
        let status = response.status();
        if !status.is_success() {
            let reason = reason_for(status);
            let raw = response.text().unwrap_or_default();
            let detail: Value = if raw.trim().is_empty() {
                Value::Null
            } else {
                serde_json::from_str(&raw).unwrap_or(Value::Null)
            };
            let message = describe_http_error(status, &detail, &reason);
            return Err(RomMError::new(message, status.as_u16(), detail, ""));
        }
        Ok(response)
    }

    fn post_form(
        &self,
        path: &str,
        params: &[(String, String)],
        boundary: &str,
        body: Vec<u8>,
        file_name: &str,
        timeout: Duration,
    ) -> Result<Value, RomMError> {
        let response =
            self.send_form(path, params, boundary, body, Some(file_name), Some(timeout))?;
        let raw = response
            .bytes()
            .map_err(|error| self.map_transport_error(error))?;
        if raw.is_empty() {
            return Ok(Value::Null);
        }
        serde_json::from_slice(&raw).map_err(|_| {
            RomMError::new(
                "The server answered that upload with something that was not JSON.",
                0,
                Value::Null,
                "",
            )
        })
    }

    // -- endpoints --------------------------------------------------------
    pub fn heartbeat(&self) -> Result<Value, RomMError> {
        let data = self.json("GET", "/api/heartbeat", &[], None, None)?;
        Ok(if data.is_object() { data } else { json!({}) })
    }

    /// Have RomM read this account's RetroAchievements again; it answers before
    /// the work is done.
    pub fn refresh_achievements(&self, user_id: i64) -> Result<Value, RomMError> {
        let path = format!("/api/users/{user_id}/ra/refresh");
        self.json(
            "POST",
            &path,
            &[],
            Some(&json!({"incremental": true})),
            None,
        )
    }

    pub fn me(&self) -> Result<Value, RomMError> {
        let data = self.json("GET", "/api/users/me", &[], None, None)?;
        Ok(if data.is_object() { data } else { json!({}) })
    }

    /// The account's client tokens, or only its own device's for a paired token.
    pub fn client_tokens(&self) -> Result<Vec<Value>, RomMError> {
        let data = self.json("GET", "/api/client-tokens", &[], None, None)?;
        Ok(data.as_array().cloned().unwrap_or_default())
    }

    pub fn platforms(&self) -> Result<Vec<Value>, RomMError> {
        let data = self.json("GET", "/api/platforms", &[], None, None)?;
        Ok(data.as_array().cloned().unwrap_or_default())
    }

    pub fn supported_platforms(&self) -> Result<Vec<Value>, RomMError> {
        let data = self.json("GET", "/api/platforms/supported", &[], None, None)?;
        Ok(data.as_array().cloned().unwrap_or_default())
    }

    pub fn roms(&self, query: &RomsQuery) -> Result<Value, RomMError> {
        let limit = query.limit.clamp(1, 500);
        let offset = query.offset;
        let mut params: Vec<(String, String)> = vec![
            ("limit".to_string(), limit.to_string()),
            ("offset".to_string(), offset.to_string()),
            ("with_total".to_string(), "true".to_string()),
        ];
        for id in &query.platform_ids {
            params.push(("platform_ids".to_string(), id.to_string()));
        }
        for id in &query.rom_ids {
            params.push(("rom_ids".to_string(), id.to_string()));
        }
        if let Some(search) = query.search.as_deref() {
            if !search.is_empty() {
                params.push(("search_term".to_string(), search.to_string()));
            }
        }
        if let Some(order_by) = query.order_by.as_deref() {
            if !order_by.is_empty() {
                params.push(("order_by".to_string(), order_by.to_string()));
                params.push(("order_dir".to_string(), query.order_dir.to_string()));
            }
        }
        if query.with_files {
            params.push(("with_files".to_string(), "true".to_string()));
        }
        if let Some(provider) = query.with_provider_metadata {
            params.push((
                "with_provider_metadata".to_string(),
                if provider { "true" } else { "false" }.to_string(),
            ));
        }
        let data = self.json("GET", "/api/roms", &params, None, None)?;
        if let Value::Array(items) = &data {
            let total = items.len();
            return Ok(json!({
                "items": data,
                "total": total,
                "limit": limit,
                "offset": offset,
            }));
        }
        Ok(data)
    }

    pub fn rom(&self, rom_id: i64) -> Result<Value, RomMError> {
        let data = self.json("GET", &format!("/api/roms/{rom_id}"), &[], None, None)?;
        Ok(if data.is_object() { data } else { json!({}) })
    }

    pub fn firmware(&self, platform_id: i64) -> Result<Vec<Value>, RomMError> {
        let params = vec![("platform_id".to_string(), platform_id.to_string())];
        let data = self.json("GET", "/api/firmware", &params, None, None)?;
        let items = if let Some(map) = data.as_object() {
            map.get("items")
                .and_then(Value::as_array)
                .cloned()
                .unwrap_or_default()
        } else {
            data.as_array().cloned().unwrap_or_default()
        };
        Ok(items)
    }

    /// Have RomM patch one game file; the answer is the patched file.  It works
    /// for minutes on a big disc before the first byte comes.
    pub fn patch_rom(
        &self,
        file_id: i64,
        fields: &[(&str, String)],
        patch: Option<(&str, &[u8])>,
    ) -> Result<Response, RomMError> {
        let boundary = format!("RomMArcade{}", uuid::Uuid::new_v4().simple());
        let mut body = Vec::new();
        for (name, value) in fields {
            let part = format!(
                "--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n"
            );
            body.extend_from_slice(part.as_bytes());
        }
        if let Some((name, content)) = patch {
            let safe = name.replace(['"', '\r', '\n'], "_");
            let part = format!(
                "--{boundary}\r\nContent-Disposition: form-data; name=\"patch_file\"; filename=\"{safe}\"\r\nContent-Type: application/octet-stream\r\n\r\n"
            );
            body.extend_from_slice(part.as_bytes());
            body.extend_from_slice(content);
            body.extend_from_slice(b"\r\n");
        }
        body.extend_from_slice(format!("--{boundary}--\r\n").as_bytes());
        let path = format!("/api/roms/{file_id}/patch");
        let patient = RomMClient {
            client: build_client(Duration::from_secs(3600), self.tls_verify)?,
            ..self.clone()
        };
        patient.send_form(&path, &[], &boundary, body, None, None)
    }

    /// `POST /api/firmware`: one BIOS file as the multipart `files` part,
    /// streamed from disk with an explicit Content-Length (the upload is up
    /// to 2 GB and must not be buffered in memory).
    pub fn upload_firmware_file(
        &self,
        platform_id: i64,
        file_name: &str,
        path: &std::path::Path,
    ) -> Result<Value, RomMError> {
        let boundary = format!("RomMArcade{}", uuid::Uuid::new_v4().simple());
        let safe = file_name.replace(['"', '\r', '\n'], "_");
        let head = format!(
            "--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; filename=\"{safe}\"\r\nContent-Type: application/octet-stream\r\n\r\n"
        );
        let tail = format!("\r\n--{boundary}--\r\n");
        let file = File::open(path).map_err(|error| {
            RomMError::new(
                format!("The BIOS file could not be read: {error}"),
                0,
                Value::Null,
                "",
            )
        })?;
        let file_len = file.metadata().map(|meta| meta.len()).unwrap_or(0);
        let total = head.len() as u64 + file_len + tail.len() as u64;
        let reader = Cursor::new(head.into_bytes())
            .chain(file)
            .chain(Cursor::new(tail.into_bytes()));
        let params = [("platform_id".to_string(), platform_id.to_string())];
        let mut request = self
            .client
            .request(reqwest::Method::POST, self.url("/api/firmware", &params))
            .header(reqwest::header::ACCEPT, "application/json")
            .header(reqwest::header::USER_AGENT, USER_AGENT)
            .header(
                reqwest::header::CONTENT_TYPE,
                format!("multipart/form-data; boundary={boundary}"),
            )
            .body(Body::sized(reader, total))
            .timeout(Duration::from_secs(1800));
        for (name, value) in &self.headers {
            if name.eq_ignore_ascii_case("authorization") {
                request = request.header(name.as_str(), value.as_str());
            }
        }
        let response = request
            .send()
            .map_err(|error| self.map_transport_error(error))?;
        let status = response.status();
        if !status.is_success() {
            let reason = reason_for(status);
            let raw = response.text().unwrap_or_default();
            let detail: Value = if raw.trim().is_empty() {
                Value::Null
            } else {
                serde_json::from_str(&raw).unwrap_or(Value::Null)
            };
            let message = describe_http_error(status, &detail, &reason);
            return Err(RomMError::new(message, status.as_u16(), detail, ""));
        }
        let raw = response
            .bytes()
            .map_err(|error| self.map_transport_error(error))?;
        if raw.is_empty() {
            return Ok(json!({}));
        }
        serde_json::from_slice(&raw).map_err(|_| {
            RomMError::new(
                "The server answered that upload with something that was not JSON.",
                0,
                Value::Null,
                "",
            )
        })
    }

    /// `POST /api/firmware/delete`: drop one firmware file from RomM and disk.
    pub fn delete_firmware(&self, firmware_id: i64) -> Result<Value, RomMError> {
        let body = json!({
            "firmware": [firmware_id],
            "delete_from_fs": [firmware_id],
        });
        let data = self.json("POST", "/api/firmware/delete", &[], Some(&body), None)?;
        Ok(if data.is_object() { data } else { json!({}) })
    }

    /// `GET /api/music/stats`: RomM soundtrack totals.
    pub fn music_stats(&self) -> Result<Value, RomMError> {
        let data = self.json("GET", "/api/music/stats", &[], None, None)?;
        Ok(or_empty_object(data))
    }

    /// `GET /api/music/{tracks|favorites|playlists/N/tracks}`: one page of tracks.
    pub fn music_track_page(
        &self,
        source: &str,
        params: &[(String, String)],
    ) -> Result<Value, RomMError> {
        let data = self.json("GET", &format!("/api/music/{source}"), params, None, None)?;
        Ok(or_empty_object(data))
    }

    /// `GET /api/roms/{id}/soundtracks/metadata`: one game's soundtrack files.
    pub fn rom_soundtracks(&self, rom_id: i64) -> Result<Vec<Value>, RomMError> {
        let path = format!("/api/roms/{rom_id}/soundtracks/metadata");
        let data = self.json("GET", &path, &[], None, None)?;
        let rows = data.as_array().cloned().unwrap_or_default();
        Ok(rows.into_iter().filter(|row| row.is_object()).collect())
    }

    /// `POST /api/roms/{id}/soundtracks`: one file into the game's
    /// `soundtrack/` folder, replacing a file of the same name.
    pub fn upload_rom_soundtrack(
        &self,
        rom_id: i64,
        file_name: &str,
        content: &[u8],
    ) -> Result<Value, RomMError> {
        self.send_multipart_file(
            &format!("/api/roms/{rom_id}/soundtracks"),
            &[],
            file_name,
            file_name,
            content,
            Duration::from_secs(600),
        )
    }

    // -- saves, channels and states --------------------------------------------

    /// A list route that answers with rows or with a page of them.
    fn rows(&self, path: &str, params: &[(&str, String)]) -> Result<Vec<Value>, RomMError> {
        let params: Vec<_> = params
            .iter()
            .map(|(key, value)| (key.to_string(), value.clone()))
            .collect();
        let mut data = self.json("GET", path, &params, None, None)?;
        if data.is_object() {
            let key = path.rsplit('/').next().unwrap_or("");
            let key = if data["items"].is_array() {
                "items"
            } else {
                key
            };
            data = data[key].take();
        }
        Ok(match data {
            Value::Array(rows) => rows.into_iter().filter(Value::is_object).collect(),
            _ => Vec::new(),
        })
    }

    fn write(&self, method: &str, path: &str, body: &Value) -> Result<Value, RomMError> {
        self.json(method, path, &[], Some(body), None)
    }

    pub fn saves(&self, rom_id: i64) -> Result<Vec<Value>, RomMError> {
        self.rows("/api/saves", &[("rom_id", rom_id.to_string())])
    }

    pub fn save(&self, save_id: i64) -> Result<Value, RomMError> {
        self.json("GET", &format!("/api/saves/{save_id}"), &[], None, None)
    }

    /// A save's bytes; with `core`, converted for the emulator that reads it.
    pub fn open_save(
        &self,
        save_id: i64,
        device_id: &str,
        core: &str,
    ) -> Result<Response, RomMError> {
        let mut params = vec![("optimistic".to_string(), "false".to_string())];
        for (key, value) in [("device_id", device_id), ("core", core)] {
            if !value.is_empty() {
                params.push((key.to_string(), value.to_string()));
            }
        }
        let path = format!("/api/saves/{save_id}/content");
        self.open(&path, &params, Some(Duration::from_secs(120)), &[])
    }

    pub fn confirm_save(&self, save_id: i64, device_id: &str, hash: &str) -> Result<(), RomMError> {
        let hash = (!hash.is_empty()).then_some(hash);
        let body = json!({"device_id": device_id, "content_hash": hash});
        let path = format!("/api/saves/{save_id}/downloaded");
        self.write("POST", &path, &body).map(|_| ())
    }

    /// One save or state file; parameters without a value are left out.
    pub fn upload_asset(
        &self,
        kind: &str,
        params: &[(&str, String)],
        file_name: &str,
        content: &[u8],
    ) -> Result<Value, RomMError> {
        let params: Vec<_> = params
            .iter()
            .filter(|(_, value)| !value.is_empty())
            .map(|(key, value)| (key.to_string(), value.clone()))
            .collect();
        self.send_multipart_file(
            &format!("/api/{kind}s"),
            &params,
            &format!("{kind}File"),
            file_name,
            content,
            Duration::from_secs(180),
        )
    }

    pub fn delete_assets(&self, kind: &str, ids: &[i64]) -> Result<Value, RomMError> {
        self.write("POST", &format!("/api/{kind}/delete"), &json!({kind: ids}))
    }

    pub fn change_save(&self, save_id: i64, what: &str, body: &Value) -> Result<Value, RomMError> {
        self.write("PUT", &format!("/api/saves/{save_id}/{what}"), body)
    }

    pub fn states(&self, rom_id: i64) -> Result<Vec<Value>, RomMError> {
        self.rows("/api/states", &[("rom_id", rom_id.to_string())])
    }

    pub fn state(&self, state_id: i64) -> Result<Value, RomMError> {
        self.json("GET", &format!("/api/states/{state_id}"), &[], None, None)
    }

    pub fn open_state(&self, state_id: i64) -> Result<Response, RomMError> {
        let path = format!("/api/states/{state_id}/content");
        self.open(&path, &[], Some(Duration::from_secs(180)), &[])
    }

    pub fn register_device(&self, payload: &Value) -> Result<Value, RomMError> {
        self.write("POST", "/api/devices", payload)
    }

    /// The devices this sign-in may see: its own, when it belongs to one.
    pub fn devices(&self) -> Result<Vec<Value>, RomMError> {
        self.rows("/api/devices", &[])
    }

    pub fn device(&self, device_id: &str) -> Result<Value, RomMError> {
        let path = format!("/api/devices/{}", quote_segment(device_id));
        self.json("GET", &path, &[], None, None)
    }

    pub fn change_device(&self, device_id: &str, body: &Value) -> Result<Value, RomMError> {
        let path = format!("/api/devices/{}", quote_segment(device_id));
        self.write("PUT", &path, body)
    }

    /// Take what was sent to this device, and list all it holds.
    pub fn claim_installs(&self, device_id: &str) -> Result<Vec<Value>, RomMError> {
        let path = format!("/api/devices/{}/installs/claim", quote_segment(device_id));
        let mut held = self.write("POST", &path, &json!({}))?;
        match held.take() {
            Value::Array(rows) => Ok(rows),
            _ => Err(RomMError::new(
                "RomM did not list what was sent to this device.",
                502,
                Value::Null,
                "",
            )),
        }
    }

    /// Say how one of those ended.
    pub fn report_install(
        &self,
        device_id: &str,
        request: &str,
        body: &Value,
    ) -> Result<Value, RomMError> {
        let (device, request) = (quote_segment(device_id), quote_segment(request));
        let path = format!("/api/devices/{device}/installs/{request}");
        self.write("PUT", &path, body)
    }

    pub fn sync_negotiate(&self, payload: &Value) -> Result<Value, RomMError> {
        self.write("POST", "/api/sync/negotiate", payload)
    }

    /// The channels of one ROM file, or the one named.
    pub fn channels(&self, key: &str, value: &str) -> Result<Vec<Value>, RomMError> {
        self.rows("/api/channels", &[(key, value.to_string())])
    }

    /// A channel's history, newest first.
    pub fn snapshots(
        &self,
        channel: &str,
        limit: usize,
        cursor: &str,
    ) -> Result<Vec<Value>, RomMError> {
        let mut params = vec![
            ("channel_id", channel.to_string()),
            ("limit", limit.to_string()),
        ];
        if !cursor.is_empty() {
            params.push(("cursor", cursor.to_string()));
        }
        self.rows("/api/snapshots", &params)
    }

    pub fn snapshot(&self, snapshot_id: i64) -> Result<Value, RomMError> {
        self.json(
            "GET",
            &format!("/api/snapshots/{snapshot_id}"),
            &[],
            None,
            None,
        )
    }

    pub fn pin_snapshot(&self, snapshot_id: i64, pinned: bool) -> Result<Value, RomMError> {
        let path = format!("/api/snapshots/{snapshot_id}");
        self.write("PATCH", &path, &json!({"is_pinned": pinned}))
    }

    /// File a snapshot by manifest.  No bytes travel: it names a save or a
    /// snapshot the server already holds.
    pub fn push_snapshot(&self, manifest: &Value, device_id: &str) -> Result<Value, RomMError> {
        let boundary = format!("----rommarcade{}", uuid::Uuid::new_v4().simple());
        let body = format!(
            "--{boundary}\r\nContent-Disposition: form-data; name=\"manifest\"\r\nContent-Type: application/json\r\n\r\n{manifest}\r\n--{boundary}--\r\n"
        );
        let mut params = Vec::new();
        if !device_id.is_empty() {
            params.push(("device_id".to_string(), device_id.to_string()));
        }
        self.post_form(
            "/api/snapshots",
            &params,
            &boundary,
            body.into_bytes(),
            "",
            Duration::from_secs(120),
        )
    }

    /// `DELETE /api/roms/{id}/soundtracks/{file_id}`.
    pub fn delete_rom_soundtrack(&self, rom_id: i64, file_id: i64) -> Result<Value, RomMError> {
        let path = format!("/api/roms/{rom_id}/soundtracks/{file_id}");
        self.json("DELETE", &path, &[], None, None)
    }

    /// `GET /api/music/{kind}`: games, albums, artists, genres, platforms, years.
    pub fn music_facet(&self, kind: &str, params: &[(String, String)]) -> Result<Value, RomMError> {
        let data = self.json("GET", &format!("/api/music/{kind}"), params, None, None)?;
        Ok(or_empty_object(data))
    }

    /// `GET /api/music/playlists`: RomM's music playlists.
    pub fn music_playlists(&self) -> Result<Vec<Value>, RomMError> {
        let data = self.json("GET", "/api/music/playlists", &[], None, None)?;
        let rows = data.as_array().cloned().unwrap_or_default();
        Ok(rows.into_iter().filter(|row| row.is_object()).collect())
    }

    /// `POST`/`DELETE /api/music/favorites`: star or unstar tracks.
    pub fn set_music_favorite(
        &self,
        rom_file_ids: &[i64],
        favorite: bool,
    ) -> Result<Value, RomMError> {
        let method = if favorite { "POST" } else { "DELETE" };
        let body = json!({"rom_file_ids": rom_file_ids});
        self.json(method, "/api/music/favorites", &[], Some(&body), None)
    }

    /// `GET /api/tasks/{id}`: RomM's background task status.
    pub fn task(&self, task_id: &str) -> Result<Value, RomMError> {
        let data = self.json(
            "GET",
            &format!("/api/tasks/{task_id}"),
            &[],
            None,
            Some(Duration::from_secs(30)),
        )?;
        Ok(if data.is_object() { data } else { json!({}) })
    }

    // -- chunked uploads ----------------------------------------------------
    /// Open an upload and answer its id.  The header only holds Latin-1, so
    /// any other name goes in the body, which RomM prefers.
    pub fn upload_start(
        &self,
        platform_id: i64,
        name: &str,
        size: u64,
        chunks: u64,
    ) -> Result<String, RomMError> {
        let ascii = |ch: char| {
            if ch.is_ascii() && !ch.is_control() {
                ch
            } else {
                '_'
            }
        };
        let header = |key: &str, value: String| (key.to_string(), value);
        let headers = [
            header("x-upload-platform", platform_id.to_string()),
            header("x-upload-filename", name.chars().map(ascii).collect()),
            header("x-upload-total-size", size.to_string()),
            header("x-upload-total-chunks", chunks.to_string()),
        ];
        let body = (!name.is_ascii()).then(|| json!({"filename": name}));
        let answer: Value = self
            .send(
                reqwest::Method::POST,
                "/api/roms/upload/start",
                &[],
                body.as_ref(),
                Some(Duration::from_secs(60)),
                &headers,
            )?
            .json()
            .unwrap_or_default();
        match answer["upload_id"].as_str() {
            Some(id) if !id.is_empty() => Ok(id.to_string()),
            _ => Err(RomMError::new(
                "RomM did not return an upload id.",
                502,
                Value::Null,
                "",
            )),
        }
    }

    pub fn upload_chunk(&self, id: &str, index: u64, data: Vec<u8>) -> Result<(), RomMError> {
        let mut request = self
            .client
            .put(self.url(&format!("/api/roms/upload/{id}"), &[]))
            .header(reqwest::header::USER_AGENT, USER_AGENT)
            .header(reqwest::header::CONTENT_TYPE, "application/octet-stream")
            .header("x-chunk-index", index)
            .timeout(Duration::from_secs(600))
            .body(data);
        for (name, value) in &self.headers {
            if name.eq_ignore_ascii_case("authorization") {
                request = request.header(name.as_str(), value.as_str());
            }
        }
        let response = request
            .send()
            .map_err(|error| self.map_transport_error(error))?;
        let status = response.status();
        if status.is_success() {
            return Ok(());
        }
        let detail: Value = response.json().unwrap_or_default();
        let message = describe_http_error(status, &detail, &reason_for(status));
        Err(RomMError::new(message, status.as_u16(), detail, ""))
    }

    /// RomM joins the pieces before it answers: 13 GB took over seven minutes.
    pub fn upload_complete(&self, id: &str) -> Result<(), RomMError> {
        let path = format!("/api/roms/upload/{id}/complete");
        let hours = Some(Duration::from_secs(7200));
        self.json("POST", &path, &[], None, hours).map(|_| ())
    }

    /// An upload that cannot be cancelled is left for RomM to expire.
    pub fn upload_cancel(&self, id: &str) {
        let path = format!("/api/roms/upload/{id}/cancel");
        let _ = self.json("POST", &path, &[], None, Some(Duration::from_secs(30)));
    }

    /// `POST /api/tasks/scan` narrowed to one platform.
    pub fn scan_platform(&self, platform_id: i64) -> Result<Value, RomMError> {
        let body = json!({"type": "quick", "platforms": [platform_id]});
        let minute = Some(Duration::from_secs(60));
        self.json("POST", "/api/tasks/scan", &[], Some(&body), minute)
    }

    /// `POST /api/tasks/scan` narrowed to one game: a quick scan of that ROM.
    pub fn scan_rom(&self, rom_id: i64) -> Result<Value, RomMError> {
        let body = json!({"type": "quick", "roms_ids": [rom_id]});
        let data = self.json(
            "POST",
            "/api/tasks/scan",
            &[],
            Some(&body),
            Some(Duration::from_secs(60)),
        )?;
        Ok(if data.is_object() { data } else { json!({}) })
    }

    /// `DELETE /api/roms/{id}/files/{file_id}`: one RomFile row and its bytes.
    pub fn delete_rom_file(&self, rom_id: i64, file_id: i64) -> Result<Value, RomMError> {
        self.json(
            "DELETE",
            &format!("/api/roms/{rom_id}/files/{file_id}"),
            &[],
            None,
            None,
        )
    }

    /// `POST /api/roms/delete`: a whole game — the row, its files on disk and
    /// its resources in one request.
    pub fn delete_rom(&self, rom_id: i64) -> Result<Value, RomMError> {
        let body = json!({"roms": [rom_id], "delete_from_fs": [rom_id]});
        let data = self.json("POST", "/api/roms/delete", &[], Some(&body), None)?;
        Ok(if data.is_object() { data } else { json!({}) })
    }

    /// `POST /api/roms/{id}/{manuals|walkthroughs}/files`: one document part.
    pub fn upload_rom_doc(
        &self,
        rom_id: i64,
        category: &str,
        file_name: &str,
        content: &[u8],
    ) -> Result<Value, RomMError> {
        let kind = if category == "manual" {
            "manuals"
        } else {
            "walkthroughs"
        };
        let path = format!("/api/roms/{rom_id}/{kind}/files");
        self.send_multipart_file(
            &path,
            &[],
            file_name,
            file_name,
            content,
            Duration::from_secs(180),
        )
    }

    /// `POST /api/roms/{id}/walkthroughs/gamefaqs`: have RomM fetch a guide.
    pub fn add_gamefaqs_walkthrough(&self, rom_id: i64, url: &str) -> Result<Value, RomMError> {
        let body = json!({"url": url});
        self.json(
            "POST",
            &format!("/api/roms/{rom_id}/walkthroughs/gamefaqs"),
            &[],
            Some(&body),
            Some(Duration::from_secs(120)),
        )
    }

    /// `DELETE /api/roms/{id}/{manuals|walkthroughs}/files/{file_id}`.
    pub fn delete_rom_doc(
        &self,
        rom_id: i64,
        category: &str,
        file_id: i64,
    ) -> Result<Value, RomMError> {
        let kind = if category == "manual" {
            "manuals"
        } else {
            "walkthroughs"
        };
        self.json(
            "DELETE",
            &format!("/api/roms/{rom_id}/{kind}/files/{file_id}"),
            &[],
            None,
            None,
        )
    }

    /// `POST /api/roms/{id}/manuals/redownload`: re-fetch the scraped manual.
    pub fn redownload_manual(&self, rom_id: i64) -> Result<Value, RomMError> {
        self.json(
            "POST",
            &format!("/api/roms/{rom_id}/manuals/redownload"),
            &[],
            None,
            Some(Duration::from_secs(180)),
        )
    }

    /// `DELETE /api/roms/{id}/manuals`: drop the scraped manual.
    pub fn delete_manual(&self, rom_id: i64) -> Result<Value, RomMError> {
        self.json(
            "DELETE",
            &format!("/api/roms/{rom_id}/manuals"),
            &[],
            None,
            None,
        )
    }

    /// `POST /api/screenshots?rom_id=N`: one screenshot part named
    /// `screenshotFile`.
    pub fn upload_screenshot(
        &self,
        rom_id: i64,
        file_name: &str,
        content: &[u8],
    ) -> Result<Value, RomMError> {
        let params = [("rom_id".to_string(), rom_id.to_string())];
        self.send_multipart_file(
            "/api/screenshots",
            &params,
            "screenshotFile",
            file_name,
            content,
            Duration::from_secs(180),
        )
    }

    /// `DELETE /api/screenshots/{screenshot_id}`.
    pub fn delete_screenshot(&self, screenshot_id: i64) -> Result<Value, RomMError> {
        self.json(
            "DELETE",
            &format!("/api/screenshots/{screenshot_id}"),
            &[],
            None,
            None,
        )
    }

    /// `GET /api/roms/{id}/similar?limit=N`: RomM's similarity rows.  Stock
    /// builds without the similarity index answer 404/405; the caller decides
    /// what that means.
    pub fn similar_roms(&self, rom_id: i64, limit: i64) -> Result<Vec<Value>, RomMError> {
        let limit = limit.clamp(1, 50);
        let params = [("limit".to_string(), limit.to_string())];
        let data = self.json(
            "GET",
            &format!("/api/roms/{rom_id}/similar"),
            &params,
            None,
            None,
        )?;
        Ok(data.as_array().cloned().unwrap_or_default())
    }

    /// `GET /api/roms/by-metadata-provider?igdb_id=N`: the local ROM carrying
    /// that IGDB id, or `None` when RomM answers 404.
    pub fn rom_by_igdb(&self, igdb_id: i64) -> Result<Option<Value>, RomMError> {
        let params = [("igdb_id".to_string(), igdb_id.to_string())];
        match self.json("GET", "/api/roms/by-metadata-provider", &params, None, None) {
            Ok(value) if value.is_object() => Ok(Some(value)),
            Ok(_) => Ok(None),
            Err(error) if error.status == 404 => Ok(None),
            Err(error) => Err(error),
        }
    }

    // -- collections ------------------------------------------------------
    pub fn collections(&self) -> Result<Vec<Value>, RomMError> {
        let data = self.json("GET", "/api/collections", &[], None, None)?;
        Ok(data.as_array().cloned().unwrap_or_default())
    }

    pub fn smart_collections(&self) -> Result<Vec<Value>, RomMError> {
        let data = self.json("GET", "/api/collections/smart", &[], None, None)?;
        Ok(data.as_array().cloned().unwrap_or_default())
    }

    pub fn create_collection(
        &self,
        name: &str,
        description: &str,
        is_public: bool,
        is_favorite: bool,
    ) -> Result<Value, RomMError> {
        let params = [
            (
                "is_public".to_string(),
                if is_public { "true" } else { "false" }.to_string(),
            ),
            (
                "is_favorite".to_string(),
                if is_favorite { "true" } else { "false" }.to_string(),
            ),
        ];
        let fields = [
            ("name".to_string(), name.to_string()),
            ("description".to_string(), description.to_string()),
        ];
        let data = self.send_multipart(
            reqwest::Method::POST,
            "/api/collections",
            &params,
            &fields,
            Duration::from_secs(60),
        )?;
        Ok(if data.is_object() { data } else { json!({}) })
    }

    /// `RomMClient.create_collection` in Python: create the row, then add any
    /// named roms (the add response is the answer, the created row otherwise).
    pub fn create_collection_with_roms(
        &self,
        name: &str,
        description: &str,
        rom_ids: &[i64],
        is_public: bool,
    ) -> Result<Value, RomMError> {
        let created = self.create_collection(name, description, is_public, false)?;
        let id = created
            .get("id")
            .and_then(|value| {
                value
                    .as_i64()
                    .or_else(|| value.as_str().and_then(|text| text.parse().ok()))
            })
            .unwrap_or(0);
        if id != 0 && !rom_ids.is_empty() {
            return self.add_collection_roms(id, rom_ids);
        }
        Ok(created)
    }

    /// `PUT /api/collections/{id}` (multipart form; the list replaces membership).
    pub fn update_collection(
        &self,
        collection_id: i64,
        name: Option<&str>,
        description: Option<&str>,
        rom_ids: &[i64],
        is_public: Option<bool>,
    ) -> Result<Value, RomMError> {
        let mut params: Vec<(String, String)> = Vec::new();
        if let Some(public) = is_public {
            params.push((
                "is_public".to_string(),
                if public { "true" } else { "false" }.to_string(),
            ));
        }
        let mut fields: Vec<(String, String)> = Vec::new();
        if let Some(name) = name {
            fields.push(("name".to_string(), name.to_string()));
        }
        if let Some(description) = description {
            fields.push(("description".to_string(), description.to_string()));
        }
        fields.push((
            "rom_ids".to_string(),
            serde_json::to_string(rom_ids).unwrap_or_else(|_| "[]".to_string()),
        ));
        let data = self.send_multipart(
            reqwest::Method::PUT,
            &format!("/api/collections/{collection_id}"),
            &params,
            &fields,
            Duration::from_secs(60),
        )?;
        Ok(if data.is_object() { data } else { json!({}) })
    }

    /// `DELETE /api/collections/{id}`.
    pub fn delete_collection(&self, collection_id: i64) -> Result<Value, RomMError> {
        self.json(
            "DELETE",
            &format!("/api/collections/{collection_id}"),
            &[],
            None,
            None,
        )
    }

    /// `GET /api/collections/virtual?type=<kind>`: read-only groupings RomM
    /// derives from metadata, one kind at a time.
    pub fn virtual_collections(&self, kind: &str) -> Result<Vec<Value>, RomMError> {
        let params = [("type".to_string(), kind.to_string())];
        let data = self.json("GET", "/api/collections/virtual", &params, None, None)?;
        Ok(data.as_array().cloned().unwrap_or_default())
    }

    pub fn add_collection_roms(
        &self,
        collection_id: i64,
        rom_ids: &[i64],
    ) -> Result<Value, RomMError> {
        let data = self.json(
            "POST",
            &format!("/api/collections/{collection_id}/roms"),
            &[],
            Some(&json!({"rom_ids": rom_ids})),
            Some(Duration::from_secs(60)),
        )?;
        Ok(if data.is_object() { data } else { json!({}) })
    }

    pub fn remove_collection_roms(
        &self,
        collection_id: i64,
        rom_ids: &[i64],
    ) -> Result<Value, RomMError> {
        let data = self.json(
            "DELETE",
            &format!("/api/collections/{collection_id}/roms"),
            &[],
            Some(&json!({"rom_ids": rom_ids})),
            Some(Duration::from_secs(60)),
        )?;
        Ok(if data.is_object() { data } else { json!({}) })
    }

    // -- notes ------------------------------------------------------------
    /// `GET /api/roms/{id}/notes`: the signed-in user's notes on one game.
    pub fn notes(&self, rom_id: i64) -> Result<Vec<Value>, RomMError> {
        let data = self.json("GET", &format!("/api/roms/{rom_id}/notes"), &[], None, None)?;
        Ok(data
            .as_array()
            .map(|rows| rows.iter().filter(|row| row.is_object()).cloned().collect())
            .unwrap_or_default())
    }

    pub fn create_note(
        &self,
        rom_id: i64,
        title: &str,
        content: &str,
        is_public: bool,
        tags: &[String],
    ) -> Result<Value, RomMError> {
        let body = json!({
            "title": title.trim(),
            "content": content,
            "is_public": is_public,
            "tags": tags,
        });
        let data = self.json(
            "POST",
            &format!("/api/roms/{rom_id}/notes"),
            &[],
            Some(&body),
            None,
        )?;
        Ok(if data.is_object() { data } else { json!({}) })
    }

    pub fn update_note(
        &self,
        rom_id: i64,
        note_id: i64,
        title: &str,
        content: &str,
        is_public: bool,
        tags: &[String],
    ) -> Result<Value, RomMError> {
        let body = json!({
            "title": title.trim(),
            "content": content,
            "is_public": is_public,
            "tags": tags,
        });
        let data = self.json(
            "PUT",
            &format!("/api/roms/{rom_id}/notes/{note_id}"),
            &[],
            Some(&body),
            None,
        )?;
        Ok(if data.is_object() { data } else { json!({}) })
    }

    pub fn delete_note(&self, rom_id: i64, note_id: i64) -> Result<Value, RomMError> {
        self.json(
            "DELETE",
            &format!("/api/roms/{rom_id}/notes/{note_id}"),
            &[],
            None,
            None,
        )
    }

    // -- device pairing ---------------------------------------------------
    pub fn device_init(&self, payload: &Value) -> Result<Value, RomMError> {
        self.json("POST", "/api/auth/device/init", &[], Some(payload), None)
    }

    pub fn device_token(&self, device_code: &str) -> Result<Value, RomMError> {
        let body = json!({"device_code": device_code});
        self.json("POST", "/api/auth/device/token", &[], Some(&body), None)
    }

    /// A waiting device, as the signed-in user sees it before approving.
    pub fn device_pending(&self, user_code: &str) -> Result<Value, RomMError> {
        let path = format!("/api/auth/device/pending/{}", quote_plus(user_code));
        self.json("GET", &path, &[], None, None)
    }

    /// Approve a waiting device with these scopes, under this name.
    pub fn device_approve(
        &self,
        user_code: &str,
        scopes: &[String],
        name: &str,
    ) -> Result<Value, RomMError> {
        let mut body = json!({"user_code": user_code, "approved_scopes": scopes});
        if !name.trim().is_empty() {
            body["device_name"] = json!(name.trim());
        }
        self.json("POST", "/api/auth/device/approve", &[], Some(&body), None)
    }

    pub fn device_deny(&self, user_code: &str) -> Result<Value, RomMError> {
        let body = json!({"user_code": user_code});
        self.json("POST", "/api/auth/device/deny", &[], Some(&body), None)
    }

    pub fn probe(&self) -> Result<Value, RomMError> {
        let heartbeat = self.heartbeat()?;
        let system = heartbeat
            .get("SYSTEM")
            .cloned()
            .unwrap_or_else(|| json!({}));
        let version = system
            .get("VERSION")
            .or_else(|| system.get("VERSION_NUMBER"))
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string();
        let mut out = json!({
            "url": self.base_url,
            "version": version,
            "system": system,
            "user": Value::Null,
            "platforms": Value::Null,
        });
        let mode = self
            .auth
            .get("mode")
            .and_then(Value::as_str)
            .unwrap_or("none");
        if mode != "none" {
            let me = self.me()?;
            out["user"] = json!({
                "id": me.get("id").cloned().unwrap_or(Value::Null),
                "username": me.get("username").cloned().unwrap_or(Value::Null),
                "role": me.get("role").cloned().unwrap_or(Value::Null),
            });
            let platforms = self.platforms()?;
            out["platforms"] = json!(platforms.len());
        }
        Ok(out)
    }
}

#[derive(Clone, Debug, Default)]
pub struct RomsQuery {
    pub platform_ids: Vec<i64>,
    pub search: Option<String>,
    pub limit: u32,
    pub offset: u32,
    pub order_by: Option<String>,
    pub order_dir: String,
    pub with_files: bool,
    pub rom_ids: Vec<i64>,
    pub with_provider_metadata: Option<bool>,
}

impl RomsQuery {
    pub fn new() -> Self {
        RomsQuery {
            limit: 60,
            order_dir: "asc".to_string(),
            ..Default::default()
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::VecDeque;
    use std::io::{Read, Write};
    use std::net::TcpListener;
    use std::sync::{Arc, Mutex};
    use std::thread;

    /// One recorded request: method, target (path+query), headers and body.
    #[derive(Clone, Debug)]
    struct Seen {
        method: String,
        target: String,
        headers: Vec<(String, String)>,
        body: String,
    }

    struct Fake {
        base: String,
        seen: Arc<Mutex<Vec<Seen>>>,
    }

    fn fake(responses: Vec<(u16, String)>) -> Fake {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let seen: Arc<Mutex<Vec<Seen>>> = Arc::new(Mutex::new(Vec::new()));
        let seen_clone = seen.clone();
        let queue = Arc::new(Mutex::new(responses.into_iter().collect::<VecDeque<_>>()));
        thread::spawn(move || {
            for stream in listener.incoming() {
                let Ok(mut stream) = stream else { continue };
                let mut buffer = Vec::new();
                let mut temp = [0u8; 4096];
                let header_end = loop {
                    let n = stream.read(&mut temp).unwrap_or(0);
                    if n == 0 {
                        break None;
                    }
                    buffer.extend_from_slice(&temp[..n]);
                    if let Some(pos) = buffer.windows(4).position(|w| w == b"\r\n\r\n") {
                        break Some(pos);
                    }
                };
                let Some(end) = header_end else { continue };
                let head = String::from_utf8_lossy(&buffer[..end]).to_string();
                let mut lines = head.lines();
                let request_line = lines.next().unwrap_or("").to_string();
                let mut parts = request_line.split(' ');
                let method = parts.next().unwrap_or("").to_string();
                let target = parts.next().unwrap_or("").to_string();
                let mut headers = Vec::new();
                let mut length = 0usize;
                for line in lines {
                    if let Some((name, value)) = line.split_once(':') {
                        let name = name.trim().to_string();
                        let value = value.trim().to_string();
                        if name.eq_ignore_ascii_case("content-length") {
                            length = value.parse().unwrap_or(0);
                        }
                        headers.push((name, value));
                    }
                }
                let mut body = buffer[end + 4..].to_vec();
                while body.len() < length {
                    let n = stream.read(&mut temp).unwrap_or(0);
                    if n == 0 {
                        break;
                    }
                    body.extend_from_slice(&temp[..n]);
                }
                seen_clone.lock().unwrap().push(Seen {
                    method,
                    target,
                    headers,
                    body: String::from_utf8_lossy(&body).to_string(),
                });
                let (status, payload) = queue
                    .lock()
                    .unwrap()
                    .pop_front()
                    .unwrap_or((200, "{}".to_string()));
                let reason = StatusCode::from_u16(status)
                    .ok()
                    .and_then(|code| code.canonical_reason())
                    .unwrap_or("Error");
                let response = format!(
                    "HTTP/1.1 {status} {reason}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{payload}",
                    payload.len()
                );
                let _ = stream.write_all(response.as_bytes());
                let _ = stream.flush();
            }
        });
        Fake {
            base: format!("http://127.0.0.1:{port}"),
            seen,
        }
    }

    fn header_of<'a>(seen: &'a Seen, name: &str) -> &'a str {
        seen.headers
            .iter()
            .find(|(key, _)| key.eq_ignore_ascii_case(name))
            .map(|(_, value)| value.as_str())
            .unwrap_or("")
    }

    #[test]
    fn client_sends_token_and_basic_auth_headers() {
        let server = fake(vec![
            (200, r#"{"ok":true}"#.to_string()),
            (200, r#"{"ok":true}"#.to_string()),
        ]);
        let token_client = RomMClient::new(
            &server.base,
            Some(json!({"mode": "token", "token": "rmm_abc"})),
            true,
            None,
        )
        .unwrap();
        token_client.heartbeat().unwrap();
        let basic_client = RomMClient::new(
            &server.base,
            Some(json!({"mode": "password", "username": "james", "password": "pw"})),
            true,
            None,
        )
        .unwrap();
        basic_client.heartbeat().unwrap();
        let seen = server.seen.lock().unwrap();
        assert_eq!(header_of(&seen[0], "Authorization"), "Bearer rmm_abc");
        assert_eq!(header_of(&seen[1], "Authorization"), "Basic amFtZXM6cHc=");
        assert_eq!(header_of(&seen[0], "User-Agent"), USER_AGENT);
    }

    #[test]
    fn roms_query_sends_repeated_platform_ids_and_same_param_names() {
        let server = fake(vec![(
            200,
            r#"{"items":[{"id":1}],"total":1,"limit":60,"offset":0}"#.to_string(),
        )]);
        let client = RomMClient::new(&server.base, None, true, None).unwrap();
        let query = RomsQuery {
            platform_ids: vec![3, 7],
            search: Some("mario".to_string()),
            limit: 60,
            offset: 0,
            order_by: Some("name".to_string()),
            order_dir: "asc".to_string(),
            with_files: true,
            rom_ids: vec![],
            with_provider_metadata: Some(false),
        };
        let data = client.roms(&query).unwrap();
        assert_eq!(data["total"], json!(1));
        let seen = server.seen.lock().unwrap();
        assert_eq!(seen[0].method, "GET");
        assert_eq!(
            seen[0].target,
            "/api/roms?limit=60&offset=0&with_total=true&platform_ids=3&platform_ids=7&search_term=mario&order_by=name&order_dir=asc&with_files=true&with_provider_metadata=false"
        );
    }

    #[test]
    fn http_errors_map_to_the_python_sentences_and_statuses() {
        let cases = vec![
            (
                401,
                r#"{"detail":"bad token"}"#,
                "The RomM server refused those credentials.",
            ),
            (
                403,
                r#"{"detail":"missing scope"}"#,
                "This RomM account is not allowed to do that.",
            ),
            (
                404,
                r#"{"detail":"no rom"}"#,
                "The RomM server has no such item.",
            ),
            (400, r#"{"detail":"Invalid request"}"#, "Invalid request"),
            (
                422,
                r#"{"detail":[{"msg":"field required"}]}"#,
                r#"[{"msg":"field required"}]"#,
            ),
            (500, r#"{"message":"boom"}"#, "boom"),
            (502, "not json", "Bad Gateway"),
        ];
        let responses: Vec<(u16, String)> = cases
            .iter()
            .map(|(status, body, _)| (*status, body.to_string()))
            .collect();
        let server = fake(responses);
        let client = RomMClient::new(&server.base, None, true, None).unwrap();
        for (status, _body, expected) in cases {
            let error = client.heartbeat().unwrap_err();
            assert_eq!(error.status, status, "{expected}");
            assert_eq!(error.message, expected, "status {status}");
        }
        let seen = server.seen.lock().unwrap();
        assert_eq!(seen.len(), 7);
    }

    #[test]
    fn non_json_success_is_a_typed_error_not_a_panic() {
        let server = fake(vec![(200, "<html>proxy page</html>".to_string())]);
        let client = RomMClient::new(&server.base, None, true, None).unwrap();
        let error = client.heartbeat().unwrap_err();
        assert_eq!(
            error.message,
            "The server answered with something that was not JSON."
        );
        assert_eq!(error.status, 0);
    }

    #[test]
    fn offline_server_is_marked_offline_with_the_base_url() {
        // Bind and drop the listener so the port refuses connections.
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        drop(listener);
        let client =
            RomMClient::new(&format!("http://127.0.0.1:{port}"), None, true, None).unwrap();
        let error = client.heartbeat().unwrap_err();
        assert_eq!(error.kind, "offline");
        assert!(error.message.contains("No RomM server answered at"));
    }

    #[test]
    fn probe_reads_heartbeat_and_identity_when_authenticated() {
        let server = fake(vec![
            (200, r#"{"SYSTEM":{"VERSION":"5.4.0"}}"#.to_string()),
            (
                200,
                r#"{"id":1,"username":"james","role":"admin"}"#.to_string(),
            ),
            (200, r#"[{"id":1},{"id":2}]"#.to_string()),
        ]);
        let client = RomMClient::new(
            &server.base,
            Some(json!({"mode": "token", "token": "rmm_x"})),
            true,
            None,
        )
        .unwrap();
        let probe = client.probe().unwrap();
        assert_eq!(probe["version"], json!("5.4.0"));
        assert_eq!(probe["user"]["username"], json!("james"));
        assert_eq!(probe["platforms"], json!(2));
        // An anonymous server is one request: no /users/me, no /platforms.
        let anon_server = fake(vec![(200, r#"{"SYSTEM":{"VERSION":"5.4.0"}}"#.to_string())]);
        let anon = RomMClient::new(&anon_server.base, None, true, None).unwrap();
        let anon_probe = anon.probe().unwrap();
        assert_eq!(anon_probe["user"], Value::Null);
        assert_eq!(anon_probe["platforms"], Value::Null);
        assert_eq!(anon_server.seen.lock().unwrap().len(), 1);
    }

    #[test]
    fn device_pairing_posts_the_documented_bodies() {
        let server = fake(vec![
            (
                200,
                r#"{"device_code":"dc","user_code":"ABCD"}"#.to_string(),
            ),
            (400, r#"{"detail":"authorization_pending"}"#.to_string()),
            (200, r#"{"access_token":"rmm_new"}"#.to_string()),
        ]);
        let client = RomMClient::new(&server.base, None, true, None).unwrap();
        let init = client
            .device_init(&json!({"client": "rommarcade"}))
            .unwrap();
        assert_eq!(init["user_code"], json!("ABCD"));
        let pending = client.device_token("dc").unwrap_err();
        assert_eq!(pending.status, 400);
        assert_eq!(pending.detail["detail"], json!("authorization_pending"));
        let approved = client.device_token("dc").unwrap();
        assert_eq!(approved["access_token"], json!("rmm_new"));
        let seen = server.seen.lock().unwrap();
        assert_eq!(seen[0].method, "POST");
        assert_eq!(seen[0].target, "/api/auth/device/init");
        assert_eq!(seen[2].body, r#"{"device_code":"dc"}"#);
    }

    #[test]
    fn path_quoting_keeps_romm_asset_queries_intact() {
        let client = RomMClient::new("http://romm.local:7676", None, true, None).unwrap();
        let url = client.url("/assets/romm/resources/a b.png?ts=2026-08-06 18:34:24", &[]);
        assert_eq!(
            url,
            "http://romm.local:7676/assets/romm/resources/a%20b.png?ts=2026-08-06%2018:34:24"
        );
    }

    #[test]
    fn collection_writes_use_multipart_forms_and_the_right_verbs() {
        let server = fake(vec![
            (200, r#"{"id": 9, "name": "Racers"}"#.to_string()),
            (200, r#"{"id": 9, "rom_ids": [1]}"#.to_string()),
            (
                200,
                r#"{"id": 4, "name": "Racers", "rom_ids": [404, 409]}"#.to_string(),
            ),
            (200, r#"{"deleted": true}"#.to_string()),
            (200, r#"[{"id": "abc", "name": "X"}]"#.to_string()),
        ]);
        let client = RomMClient::new(&server.base, None, true, None).unwrap();
        let created = client
            .create_collection_with_roms("Racers", "desc", &[1], false)
            .unwrap();
        assert_eq!(created["rom_ids"], json!([1]));
        let updated = client
            .update_collection(4, Some("Racers"), None, &[404, 409], Some(true))
            .unwrap();
        assert_eq!(updated["name"], json!("Racers"));
        client.delete_collection(4).unwrap();
        let virt = client.virtual_collections("genre").unwrap();
        assert_eq!(virt.len(), 1);

        let seen = server.seen.lock().unwrap();
        assert_eq!(seen.len(), 5, "create, add roms, update, delete, virtual");
        assert_eq!(seen[0].method, "POST");
        assert_eq!(
            seen[0].target,
            "/api/collections?is_public=false&is_favorite=false"
        );
        assert!(seen[0].body.contains("name=\"name\"\r\n\r\nRacers"));
        assert!(seen[0].body.contains("name=\"description\"\r\n\r\ndesc"));
        assert_eq!(seen[1].method, "POST");
        assert_eq!(seen[1].target, "/api/collections/9/roms");
        assert_eq!(seen[1].body, r#"{"rom_ids":[1]}"#);
        assert_eq!(seen[2].method, "PUT");
        assert_eq!(seen[2].target, "/api/collections/4?is_public=true");
        assert!(seen[2].body.contains("name=\"name\"\r\n\r\nRacers"));
        assert!(seen[2].body.contains("[404,409]"));
        assert!(!seen[2].body.contains("name=\"description\""));
        assert_eq!(seen[3].method, "DELETE");
        assert_eq!(seen[3].target, "/api/collections/4");
        assert_eq!(seen[4].method, "GET");
        assert_eq!(seen[4].target, "/api/collections/virtual?type=genre");
    }

    #[test]
    fn a_stream_may_last_longer_than_its_idle_limit_but_not_stall() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let base = format!("http://{}", listener.local_addr().unwrap());
        thread::spawn(move || {
            for mut stream in listener.incoming().flatten() {
                thread::spawn(move || {
                    let mut request = [0u8; 4096];
                    let read = stream.read(&mut request).unwrap();
                    let stalls = request[..read].starts_with(b"GET /stall");
                    stream
                        .write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 6\r\n\r\n")
                        .unwrap();
                    for _ in 0..6 {
                        if stalls {
                            thread::sleep(Duration::from_secs(5));
                        }
                        thread::sleep(Duration::from_millis(250));
                        let _ = stream.write_all(b"x");
                    }
                });
            }
        });
        let client = RomMClient::new(&base, None, true, None).unwrap();
        let idle = Duration::from_millis(1000);
        let mut body = Vec::new();
        let read = |path: &str, body: &mut Vec<u8>| {
            client
                .open_stream(path, idle, &[])
                .unwrap()
                .read_to_end(body)
        };
        read("/slow", &mut body).unwrap();
        assert_eq!(body, b"xxxxxx");
        assert!(read("/stall", &mut body).is_err());
    }
}
