//! The address the window loads: a loopback HTTP server.
//!
//! Pages fetch covers, manuals and audio by plain URL (`<img>`, `<audio>`,
//! `<iframe>`), which a Tauri command cannot answer, and WebKitGTK does not
//! play media from a custom scheme.  This server answers those, the web bundle
//! and uploads; every other request of the page is a command.
//!
//! It speaks just enough HTTP/1.1 for one browser on the same machine: one
//! thread per connection, bodies by `Content-Length` only.

mod logo;
pub mod media;

use std::io::{BufRead, BufReader, Read, Write};
use std::net::{IpAddr, Ipv4Addr, Shutdown, TcpListener, TcpStream};
use std::sync::Arc;
use std::time::Duration;

use serde_json::{json, Value};

use crate::commands::core::{CommandError, CoreState};
use crate::commands::uploads;
use crate::domain::lock::LockError;
use crate::domain::{page_settings, themes};

const HEAD_LIMIT: u64 = 64 * 1024;
/// An idle keep-alive connection gives its thread back after this long.
const IDLE_TIMEOUT: Duration = Duration::from_secs(30);

/// One file of the web bundle: its bytes and MIME type.
pub type Assets = Box<dyn Fn(&str) -> Option<(Vec<u8>, String)> + Send + Sync>;

pub struct Request {
    pub method: String,
    /// The path as sent, without the query.
    pub path: String,
    pub query: Vec<(String, String)>,
    headers: Vec<(String, String)>,
}

impl Request {
    pub fn header(&self, name: &str) -> Option<&str> {
        self.headers
            .iter()
            .find(|(key, _)| key.eq_ignore_ascii_case(name))
            .map(|(_, value)| value.as_str())
    }

    pub fn query(&self, name: &str) -> &str {
        self.query
            .iter()
            .find(|(key, _)| key == name)
            .map(|(_, value)| value.as_str())
            .unwrap_or("")
    }

    pub fn flag(&self, name: &str) -> bool {
        matches!(
            self.query(name).to_lowercase().as_str(),
            "1" | "true" | "yes"
        )
    }

    fn is_read(&self) -> bool {
        self.method == "GET" || self.method == "HEAD"
    }

    fn content_length(&self) -> u64 {
        self.header("content-length")
            .and_then(|value| value.trim().parse().ok())
            .unwrap_or(0)
    }
}

pub enum Body {
    Bytes(Vec<u8>),
    /// RomM's answer as it arrives, with its length when RomM said one.
    Stream(Box<dyn Read + Send>, Option<u64>),
}

pub struct Reply {
    pub status: u16,
    pub headers: Vec<(&'static str, String)>,
    pub body: Body,
}

impl Reply {
    pub fn bytes(content_type: &str, cache: &str, body: Vec<u8>) -> Self {
        Reply {
            status: 200,
            headers: vec![
                ("Content-Type", content_type.to_string()),
                ("Cache-Control", cache.to_string()),
            ],
            body: Body::Bytes(body),
        }
    }

    fn json(status: u16, value: &Value) -> Self {
        Reply {
            status,
            headers: vec![("Content-Type", "application/json; charset=utf-8".into())],
            body: Body::Bytes(value.to_string().into_bytes()),
        }
    }
}

impl From<CommandError> for Reply {
    fn from(error: CommandError) -> Self {
        let mut body = serde_json::to_value(&error).unwrap_or_else(|_| json!({}));
        // `status` is the invoke channel's field; HTTP has its own place for it.
        if let Some(map) = body.as_object_mut() {
            map.remove("status");
            if map.get("romm_status").is_some_and(Value::is_null) {
                map.remove("romm_status");
            }
        }
        Reply::json(error.status, &body)
    }
}

/// A loopback port that stays the same from launch to launch.  The webview
/// keeps a page's storage by address, port included, and leaves a file behind
/// for each one.  What the page has to keep is in `page_settings`, so another
/// port costs nothing.  The last port is kept in `memo` and taken again; only
/// when another program holds it is a new one picked, and remembered.
fn steady_listener(memo: &std::path::Path) -> std::io::Result<TcpListener> {
    let last = std::fs::read_to_string(memo)
        .ok()
        .and_then(|text| text.trim().parse::<u16>().ok())
        .filter(|port| *port > 0);
    if let Some(listener) =
        last.and_then(|port| TcpListener::bind((Ipv4Addr::LOCALHOST, port)).ok())
    {
        return Ok(listener);
    }
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0))?;
    if let Some(folder) = memo.parent() {
        let _ = std::fs::create_dir_all(folder);
    }
    let _ = std::fs::write(memo, listener.local_addr()?.port().to_string());
    Ok(listener)
}

pub struct Front {
    core: Arc<CoreState>,
    assets: Assets,
    port: u16,
}

impl Front {
    /// Bind a loopback port and serve it until the process exits.
    pub fn start(core: Arc<CoreState>, assets: Assets) -> std::io::Result<Arc<Self>> {
        let listener = steady_listener(&crate::domain::paths::data_dir().join("front-port"))?;
        let front = Arc::new(Front {
            core,
            assets,
            port: listener.local_addr()?.port(),
        });
        let server = front.clone();
        std::thread::Builder::new()
            .name("front-accept".to_string())
            .spawn(move || {
                for stream in listener.incoming() {
                    let Ok(stream) = stream else {
                        // Out of file descriptors: do not spin on the error.
                        std::thread::sleep(Duration::from_millis(50));
                        continue;
                    };
                    let server = server.clone();
                    let _ = std::thread::Builder::new()
                        .name("front-conn".to_string())
                        .spawn(move || server.serve(stream));
                }
            })?;
        Ok(front)
    }

    pub fn url(&self) -> String {
        format!("http://127.0.0.1:{}/", self.port)
    }

    fn serve(&self, stream: TcpStream) {
        let _ = stream.set_read_timeout(Some(IDLE_TIMEOUT));
        let _ = stream.set_nodelay(true);
        let Ok(mut writer) = stream.try_clone() else {
            return;
        };
        let mut reader = BufReader::new(stream);
        while let Some(request) = read_request(&mut reader) {
            let head = request.method == "HEAD";
            // A body nobody reads would be parsed as the next request.
            let keep = request.content_length() == 0
                && !request
                    .header("connection")
                    .is_some_and(|value| value.eq_ignore_ascii_case("close"));
            let reply = if let Some(reason) = refusal(&request) {
                println!(
                    "rommarcade: front: refused {} {}: {reason}",
                    request.method, request.path
                );
                Reply::json(
                    403,
                    &json!({"error": "RomMArcade only answers its own window.", "code": reason}),
                )
            } else if let Some(reply) = self.answer(&request) {
                reply
            } else if let Some(reply) = self.upload(&request, &mut reader) {
                let _ = write_reply(&mut writer, reply, head, false);
                // Closing on bytes the browser still sends would lose the
                // answer, so read what is left of them.
                let _ = writer.shutdown(Shutdown::Write);
                let _ = std::io::copy(&mut reader, &mut std::io::sink());
                return;
            } else {
                Reply::from(CommandError::new(404, "There is no such address."))
            };
            // A stream can end early, and then only closing says so.
            let keep = keep && matches!(reply.body, Body::Bytes(_));
            if write_reply(&mut writer, reply, head, keep).is_err() || !keep {
                return;
            }
        }
    }

    /// Everything read; `None` when the address is not one of these.
    fn answer(&self, request: &Request) -> Option<Reply> {
        if !request.is_read() {
            return None;
        }
        if request.path == "/api/pad/edges" {
            return Some(Reply::json(200, &self.pad_edges(request)));
        }
        if let Some(rest) = request.path.strip_prefix("/api/theme-store") {
            return self.theme_store(rest);
        }
        if let Some(rest) = request.path.strip_prefix("/api/themes") {
            return self.theme(rest);
        }
        if request.path.starts_with("/api/") {
            return media::route(&self.core, request)
                .map(|result| result.unwrap_or_else(Reply::from));
        }
        Some(self.asset(&request.path))
    }

    /// Big Picture's themes: the list, or one file of a theme.
    fn theme(&self, rest: &str) -> Option<Reply> {
        let root = crate::domain::paths::data_dir().join("themes");
        if rest.is_empty() {
            return Some(Reply::json(200, &themes::list(&root)));
        }
        let (id, name) = rest.strip_prefix('/')?.split_once('/')?;
        let name = percent_decode(name, false);
        let found = themes::file(&root, id, &name)
            .and_then(|(path, kind)| Some((std::fs::read(path).ok()?, kind)));
        Some(match found {
            // Someone making a theme reloads to see an edit.
            Some((bytes, kind)) => Reply::bytes(kind, "no-cache", bytes),
            None => Reply::from(CommandError::new(404, "The theme has no such file.")),
        })
    }

    /// The themes that can be got: the list, or the picture of one.
    fn theme_store(&self, rest: &str) -> Option<Reply> {
        let store = crate::commands::themes::store();
        let answer = if rest.is_empty() {
            store.list().map(|list| Reply::json(200, &list))
        } else {
            let id = rest.strip_prefix('/')?.strip_suffix("/preview")?;
            store
                .preview(id)
                .map(|(bytes, kind)| Reply::bytes(kind, "max-age=300", bytes))
        };
        Some(answer.unwrap_or_else(|failure| Reply::from(CommandError::from(failure))))
    }

    /// The controller presses since the page last asked.
    fn pad_edges(&self, request: &Request) -> Value {
        let config = self.core.status.config().get();
        let pad = &config["web"]["pad"];
        if !cfg!(target_os = "linux") || pad["bridge"] == false {
            return json!({"edges": [], "cursor": 0, "bridge": false});
        }
        let core = self.core.clone();
        let playing = move || core.play.session()["active"] == true;
        let device = pad["device"].as_str().unwrap_or("");
        let kind = config["controller"]["profile"].as_str().unwrap_or("");
        let kind = if kind == "auto" { "" } else { kind };
        self.core.pads.start(device, kind, playing);
        let wait = request.query("wait").parse().unwrap_or(0).min(1000);
        let since = request.query("since").parse().unwrap_or(0);
        self.core.pads.poll(since, Duration::from_millis(wait))
    }

    /// The two uploads whose body is the file itself.
    fn upload(&self, request: &Request, reader: &mut dyn Read) -> Option<Reply> {
        if request.method != "POST" {
            return None;
        }
        let parts: Vec<&str> = request.path.split('/').collect();
        let platform = match parts.as_slice() {
            ["", "api", "platforms", platform, "upload"] => Some(percent_decode(platform, false)),
            ["", "api", "firmware", "upload-stream"] => None,
            _ => return None,
        };
        if !self.core.operator.writes_allowed(self.core.status.config()) {
            return Some(Reply::from(CommandError::from(LockError::locked())));
        }
        let (name, length) = (request.query("name"), request.content_length());
        let answer = match platform {
            Some(platform) => {
                let folder = request.query("folder");
                uploads::receive_rom(&self.core, &platform, name, folder, length, reader)
            }
            None => {
                let platform = request.query("platform_id").parse().unwrap_or(0);
                uploads::receive_firmware(&self.core, platform, name, length, reader)
            }
        };
        Some(match answer {
            Ok(answer) => Reply::json(200, &answer),
            Err(error) => Reply::from(error),
        })
    }

    /// The web bundle, with the Python service's page names and SPA fallback.
    fn asset(&self, path: &str) -> Reply {
        let decoded = percent_decode(path, false);
        let clean = decoded.trim_matches('/');
        let name = match clean {
            "" => "index.html",
            "kiosk" | "bigpicture" => "kiosk.html",
            other => other,
        };
        let is_file = name.rsplit('/').next().unwrap_or("").contains('.');
        let missing = || Reply::from(CommandError::new(404, "Not found."));
        if name.split('/').any(|part| part == "..") || name.contains('\\') {
            return missing();
        }
        let found = if is_file {
            // Tauri's resolver answers index.html for an unknown name.
            (self.assets)(name)
                .filter(|(_, mime)| name.ends_with(".html") || !mime.starts_with("text/html"))
        } else {
            (self.assets)("index.html")
        };
        let Some((bytes, mime)) = found else {
            return missing();
        };
        let mime = if (mime.starts_with("text/") || mime.ends_with("javascript"))
            && !mime.contains("charset")
        {
            format!("{mime}; charset=utf-8")
        } else {
            mime
        };
        let bytes = if name_is_page(name, is_file) {
            let page = page_settings::put_in(bytes, page_settings::read(&page_settings::path()));
            if crate::is_tv() {
                mark_tv(page)
            } else {
                page
            }
        } else {
            bytes
        };
        // An update replaces the bundle: always revalidate.
        Reply::bytes(&mime, "no-cache", bytes)
    }
}

fn name_is_page(name: &str, is_file: bool) -> bool {
    !is_file || name.ends_with(".html")
}

/// `<html data-tv>`: the page knows it is on a TV before it draws anything.
fn mark_tv(page: Vec<u8>) -> Vec<u8> {
    match String::from_utf8(page) {
        Ok(text) => text.replacen("<html ", "<html data-tv ", 1).into_bytes(),
        Err(error) => error.into_bytes(),
    }
}

/// `request_guard.py` for a server only this machine's window uses: a foreign
/// `Host` is DNS rebinding, a foreign `Origin` is another page's request.
fn refusal(request: &Request) -> Option<&'static str> {
    let host = request.header("host").unwrap_or("").trim().to_lowercase();
    let name = match host.strip_prefix('[') {
        Some(rest) => rest.split(']').next().unwrap_or(""),
        None => host.split(':').next().unwrap_or(""),
    };
    let local = name == "localhost" || name.parse::<IpAddr>().is_ok_and(|ip| ip.is_loopback());
    if !host.is_empty() && !local {
        return Some("forbidden_host");
    }
    match request.header("origin") {
        Some(origin) if origin.trim().to_lowercase() != format!("http://{host}") => {
            Some("forbidden_origin")
        }
        _ => None,
    }
}

fn read_request(reader: &mut BufReader<TcpStream>) -> Option<Request> {
    let mut limited = reader.by_ref().take(HEAD_LIMIT);
    let mut line = String::new();
    limited.read_line(&mut line).ok().filter(|read| *read > 0)?;
    let mut parts = line.split_whitespace();
    let method = parts.next()?.to_string();
    let target = parts.next()?.to_string();
    if !target.starts_with('/') {
        return None;
    }
    let mut headers = Vec::new();
    loop {
        let mut line = String::new();
        // EOF, or a head over the limit, before the blank line.
        limited.read_line(&mut line).ok().filter(|read| *read > 0)?;
        if !line.ends_with('\n') {
            return None;
        }
        let line = line.trim_end();
        if line.is_empty() {
            break;
        }
        let (name, value) = line.split_once(':')?;
        headers.push((name.to_string(), value.trim().to_string()));
    }
    let (path, query) = target.split_once('?').unwrap_or((&target, ""));
    Some(Request {
        method,
        path: path.to_string(),
        query: parse_query(query),
        headers,
    })
}

fn parse_query(query: &str) -> Vec<(String, String)> {
    query
        .split('&')
        .filter(|pair| !pair.is_empty())
        .map(|pair| {
            let (name, value) = pair.split_once('=').unwrap_or((pair, ""));
            (percent_decode(name, true), percent_decode(value, true))
        })
        .collect()
}

pub fn percent_decode(text: &str, plus_is_space: bool) -> String {
    let bytes = text.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut at = 0;
    while at < bytes.len() {
        let escaped = (bytes[at] == b'%')
            .then(|| bytes.get(at + 1..at + 3))
            .flatten()
            .filter(|digits| digits.iter().all(u8::is_ascii_hexdigit))
            .and_then(|digits| std::str::from_utf8(digits).ok())
            .and_then(|digits| u8::from_str_radix(digits, 16).ok());
        match escaped {
            Some(byte) => {
                out.push(byte);
                at += 3;
            }
            None => {
                out.push(if plus_is_space && bytes[at] == b'+' {
                    b' '
                } else {
                    bytes[at]
                });
                at += 1;
            }
        }
    }
    String::from_utf8_lossy(&out).into_owned()
}

fn write_reply(
    writer: &mut TcpStream,
    reply: Reply,
    head: bool,
    keep: bool,
) -> std::io::Result<()> {
    let mut out = format!("HTTP/1.1 {} \r\n", reply.status);
    for (name, value) in &reply.headers {
        // A header value from RomM must not be able to start another header.
        let value: String = value.chars().filter(|ch| !ch.is_control()).collect();
        out.push_str(&format!("{name}: {value}\r\n"));
    }
    let length = match &reply.body {
        Body::Bytes(bytes) => Some(bytes.len() as u64),
        Body::Stream(_, length) => *length,
    };
    if let Some(length) = length {
        out.push_str(&format!("Content-Length: {length}\r\n"));
    }
    out.push_str(&format!(
        "X-Content-Type-Options: nosniff\r\nReferrer-Policy: no-referrer\r\nConnection: {}\r\n\r\n",
        if keep { "keep-alive" } else { "close" },
    ));
    writer.write_all(out.as_bytes())?;
    if !head {
        match reply.body {
            Body::Bytes(bytes) => writer.write_all(&bytes)?,
            Body::Stream(mut stream, _) => {
                std::io::copy(&mut stream, writer)?;
            }
        }
    }
    writer.flush()
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;

    #[test]
    fn the_page_keeps_its_port_from_launch_to_launch() {
        let dir = std::env::temp_dir().join(format!("rm-front-port-{}", std::process::id()));
        let memo = dir.join("front-port");
        let _ = std::fs::remove_dir_all(&dir);
        let first = steady_listener(&memo).unwrap();
        let port = first.local_addr().unwrap().port();
        assert_eq!(std::fs::read_to_string(&memo).unwrap(), port.to_string());
        drop(first);
        let again = steady_listener(&memo).unwrap();
        assert_eq!(again.local_addr().unwrap().port(), port);
        // Held by someone else: a new port, remembered for next time.
        let other = steady_listener(&memo).unwrap();
        let moved = other.local_addr().unwrap().port();
        assert_ne!(moved, port);
        assert_eq!(std::fs::read_to_string(&memo).unwrap(), moved.to_string());
        let _ = std::fs::remove_dir_all(&dir);
    }

    /// One request as a stub server sees it: its first line and its body.
    pub(crate) fn read_whole(reader: &mut BufReader<TcpStream>) -> Option<(String, Vec<u8>)> {
        let request = read_request(reader)?;
        let mut body = vec![0; request.content_length() as usize];
        reader.read_exact(&mut body).ok()?;
        Some((format!("{} {}", request.method, request.path), body))
    }

    fn front() -> Arc<Front> {
        let assets: Assets = Box::new(|name| {
            let html = || (b"<html>".to_vec(), "text/html".to_string());
            Some(match name {
                "kiosk.html" => (b"<head></head>cabinet".to_vec(), "text/html".to_string()),
                "assets/app.js" => (b"js".to_vec(), "text/javascript".to_string()),
                _ => html(),
            })
        });
        let dir = crate::commands::core::tests::temp_dir("front");
        let core = crate::commands::core::tests::core_for(&dir, "http://127.0.0.1:1");
        Front::start(Arc::new(core), assets).unwrap()
    }

    fn send(port: u16, request: &str) -> String {
        let mut stream = TcpStream::connect(("127.0.0.1", port)).unwrap();
        stream.write_all(request.as_bytes()).unwrap();
        let mut out = Vec::new();
        stream.read_to_end(&mut out).unwrap();
        String::from_utf8_lossy(&out).into_owned()
    }

    fn get(front: &Front, path: &str) -> String {
        send(
            front.port,
            &format!("GET {path} HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n"),
        )
    }

    #[test]
    fn a_tv_marks_the_page_once() {
        let page = mark_tv(b"<!doctype html><html lang=\"en\"><p><html x></p>".to_vec());
        assert_eq!(
            page,
            b"<!doctype html><html data-tv lang=\"en\"><p><html x></p>"
        );
        assert!(name_is_page("kiosk.html", true) && name_is_page("library", false));
        assert!(!name_is_page("app.js", true) && !crate::is_tv());
    }

    #[test]
    fn a_refused_upload_still_gets_its_answer() {
        let front = front();
        let body = "x".repeat(3 * 1024 * 1024);
        for (target, sentence) in [
            (
                "/api/platforms/nes/upload",
                "A file name (?name=) is required.",
            ),
            ("/api/firmware/upload-stream?name=a", "are required."),
        ] {
            let answer = send(
                front.port,
                &format!(
                    "POST {target} HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\
                     Content-Length: {}\r\n\r\n{body}",
                    body.len()
                ),
            );
            assert!(answer.starts_with("HTTP/1.1 400"), "{answer}");
            assert!(answer.contains(sentence), "{answer}");
        }
    }

    #[test]
    fn the_bundle_is_served_with_the_page_names_and_the_spa_fallback() {
        let front = front();
        let page = get(&front, "/game/12");
        assert!(page.starts_with("HTTP/1.1 200"), "{page}");
        assert!(page.contains("Content-Type: text/html; charset=utf-8"));
        assert!(page.contains("Cache-Control: no-cache"));
        assert!(page.contains("X-Content-Type-Options: nosniff"));
        assert!(page.ends_with("<html>"));
        for path in ["/kiosk", "/bigpicture/"] {
            let page = get(&front, path);
            assert!(page.ends_with("</script></head>cabinet"), "{page}");
            assert!(page.contains("id=\"kept\">"), "{page}");
        }
        assert!(get(&front, "/assets/app.js").ends_with("js"));
        for missing in ["/assets/gone.js", "/%2e%2e/secret.txt", "/..%5cx.txt"] {
            assert!(
                get(&front, missing).starts_with("HTTP/1.1 404"),
                "{missing}"
            );
        }
    }

    #[test]
    fn themes_are_listed_and_a_file_outside_one_is_not_there() {
        let front = front();
        let list = get(&front, "/api/themes");
        assert!(list.starts_with("HTTP/1.1 200"), "{list}");
        assert!(list.contains("\"folder\"") && list.contains("\"themes\""));
        for missing in [
            "/api/themes/none/a.png",
            "/api/themes/x/%2e%2e/%2e%2e/a.png",
        ] {
            let answer = get(&front, missing);
            assert!(answer.starts_with("HTTP/1.1 404"), "{missing}: {answer}");
        }
    }

    #[test]
    fn other_hosts_and_origins_are_refused() {
        let front = front();
        let ask = |headers: &str| {
            send(
                front.port,
                &format!("GET / HTTP/1.1\r\n{headers}Connection: close\r\n\r\n"),
            )
        };
        assert!(ask("Host: evil.example:80\r\n").contains("forbidden_host"));
        assert!(ask("Host: 192.168.1.5\r\n").contains("forbidden_host"));
        assert!(ask("Host: 127.0.0.1:1\r\nOrigin: http://evil.example\r\n")
            .contains("forbidden_origin"));
        assert!(ask("Host: 127.0.0.1:1\r\nOrigin: null\r\n").contains("forbidden_origin"));
        assert!(
            ask("Host: 127.0.0.1:1\r\nOrigin: http://127.0.0.1:2\r\n").contains("forbidden_origin")
        );
        assert!(
            ask("Host: 127.0.0.1:1\r\nOrigin: http://127.0.0.1:1\r\n").starts_with("HTTP/1.1 200")
        );
    }

    #[test]
    fn an_unknown_address_is_not_found() {
        let front = front();
        let answer = get(&front, "/api/nothing");
        assert!(answer.starts_with("HTTP/1.1 404 "), "{answer}");
        let host = "Host: localhost\r\nContent-Length: 2\r\n\r\n{}";
        let answer = send(front.port, &format!("POST /api/nothing HTTP/1.1\r\n{host}"));
        assert!(answer.starts_with("HTTP/1.1 404 "), "{answer}");
    }

    #[test]
    fn a_connection_serves_several_requests_and_head_has_no_body() {
        let front = front();
        let answers = send(
            front.port,
            "HEAD / HTTP/1.1\r\nHost: localhost\r\n\r\nGET /kiosk HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n",
        );
        assert_eq!(answers.matches("HTTP/1.1 200").count(), 2, "{answers}");
        assert!(answers.contains("Content-Length: 6"));
        assert!(!answers.contains("<html>"));
        assert!(answers.ends_with("cabinet"));
    }

    #[test]
    fn queries_decode_like_the_python_parser() {
        let query = parse_query("path=%2Fassets%2Fa+b.png&lock=1&bad=%zz");
        assert_eq!(query[0].1, "/assets/a b.png");
        assert_eq!(query[2].1, "%zz");
    }

    #[test]
    fn a_stream_closes_its_connection_and_keeps_romms_length() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let mut client = TcpStream::connect(listener.local_addr().unwrap()).unwrap();
        let (mut server, _) = listener.accept().unwrap();
        // RomM promised nine bytes and stopped after four.
        let reply = Reply {
            status: 206,
            headers: vec![("Content-Type", "audio/mpeg".into())],
            body: Body::Stream(Box::new(&b"\x00\xffok"[..]), Some(9)),
        };
        write_reply(&mut server, reply, false, false).unwrap();
        drop(server);
        let mut out = Vec::new();
        client.read_to_end(&mut out).unwrap();
        let text = String::from_utf8_lossy(&out);
        assert!(text.contains("Content-Length: 9\r\n"), "{text}");
        assert!(text.contains("Connection: close\r\n"), "{text}");
        assert!(out.ends_with(b"\r\n\r\n\x00\xffok"));
    }

    #[test]
    fn the_pad_route_answers_where_the_engine_does_not() {
        let front = front();
        let answer = get(&front, "/api/pad/edges?since=0&wait=1");
        let bridge = format!("\"bridge\":{}", cfg!(target_os = "linux"));
        assert!(answer.contains(&bridge), "{answer}");
        let off = json!({"web": {"pad": {"bridge": false}}});
        front.core.status.config().update(&off).unwrap();
        let answer = get(&front, "/api/pad/edges?since=0&wait=1");
        assert!(answer.contains("\"bridge\":false"), "{answer}");
    }
}
