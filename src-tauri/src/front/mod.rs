//! The address the window loads: a loopback HTTP server in front of the sidecar.
//!
//! Pages fetch covers, manuals and audio by plain URL (`<img>`, `<audio>`,
//! `<iframe>`), which a Tauri command cannot answer, and WebKitGTK does not
//! play media from a custom scheme.  This server answers the routes that have
//! a Rust owner plus the web bundle, and relays everything else to the Python
//! sidecar unchanged, so a route moves here without the page knowing.
//!
//! It speaks just enough HTTP/1.1 for one browser on the same machine: one
//! thread per connection, bodies by `Content-Length` only.

mod logo;
pub mod media;

use std::io::{BufRead, BufReader, Read, Write};
use std::net::{IpAddr, Ipv4Addr, Shutdown, SocketAddr, TcpListener, TcpStream};
use std::sync::atomic::Ordering;
use std::sync::Arc;
use std::time::Duration;

use serde_json::{json, Value};

use crate::commands::core::{sidecar_call, CommandError, CoreState};
use crate::commands::uploads;
use crate::domain::lock::LockError;

const HEAD_LIMIT: u64 = 64 * 1024;
/// An idle keep-alive connection gives its thread back after this long.
const IDLE_TIMEOUT: Duration = Duration::from_secs(30);
const CONNECT_TIMEOUT: Duration = Duration::from_secs(3);

/// One file of the web bundle: its bytes and MIME type.
pub type Assets = Box<dyn Fn(&str) -> Option<(Vec<u8>, String)> + Send + Sync>;

pub struct Request {
    pub method: String,
    /// The path as sent, without the query.
    pub path: String,
    pub query: Vec<(String, String)>,
    target: String,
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

pub struct Front {
    core: Arc<CoreState>,
    assets: Assets,
    port: u16,
}

impl Front {
    /// Bind a loopback port and serve it until the process exits.
    pub fn start(core: Arc<CoreState>, assets: Assets) -> std::io::Result<Arc<Self>> {
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0))?;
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

    /// Where requests without a Rust owner go.
    pub fn set_sidecar(&self, port: u16) {
        self.core.sidecar_port.store(port, Ordering::Relaxed);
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
                match self.relay(&request, &mut reader, &mut writer) {
                    Ok(()) => return,
                    Err(reply) => reply,
                }
            };
            // A stream can end early, and then only closing says so.
            let keep = keep && matches!(reply.body, Body::Bytes(_));
            if write_reply(&mut writer, reply, head, keep).is_err() || !keep {
                return;
            }
        }
    }

    /// The Rust half; `None` sends the request to the sidecar.
    fn answer(&self, request: &Request) -> Option<Reply> {
        if !request.is_read() {
            return None;
        }
        if request.path == "/api/pad/edges" {
            // The page reads the pad itself in this shell: say there is no
            // bridge, so it stops asking.
            let none = json!({"edges": [], "cursor": 0, "wait_ms": 0, "bridge": false});
            return Some(Reply::json(200, &none));
        }
        if request.path == "/api/status" {
            return self.status(request);
        }
        if request.path.starts_with("/api/") {
            return media::route(&self.core, request)
                .map(|result| result.unwrap_or_else(Reply::from));
        }
        Some(self.asset(&request.path))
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

    /// The sidecar's status with the sections Rust owns in place of its own.
    /// Without an answer, the relay reports what is wrong with the sidecar.
    fn status(&self, request: &Request) -> Option<Reply> {
        let mut status = sidecar_call(&self.core, &request.target).ok()?;
        let sections = status.as_object_mut()?;
        sections.insert("update".into(), self.core.updates.snapshot());
        sections.insert("game_session".into(), self.core.play.session());
        Some(Reply::json(200, &status))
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
        // An update replaces the bundle: always revalidate.
        Reply::bytes(&mime, "no-cache", bytes)
    }

    /// Pass one request to the sidecar and its answer back, byte for byte.
    /// `Err` is an answer for a sidecar that could not be reached.
    fn relay(
        &self,
        request: &Request,
        reader: &mut BufReader<TcpStream>,
        writer: &mut TcpStream,
    ) -> Result<(), Reply> {
        let unreachable = || {
            Reply::from(CommandError::new(
                502,
                "The RomMArcade service is not answering.",
            ))
        };
        if request.header("transfer-encoding").is_some() {
            return Err(Reply::from(CommandError::new(
                411,
                "The upload must be sent with a Content-Length.",
            )));
        }
        let port = self.core.sidecar_port.load(Ordering::Relaxed);
        if port == 0 {
            return Err(unreachable());
        }
        let address = SocketAddr::from(([127, 0, 0, 1], port));
        let mut upstream =
            TcpStream::connect_timeout(&address, CONNECT_TIMEOUT).map_err(|_| unreachable())?;
        let _ = upstream.set_nodelay(true);
        // One request per upstream connection, so its answer ends at EOF.
        let mut head = format!("{} {} HTTP/1.1\r\n", request.method, request.target);
        for (name, value) in &request.headers {
            if !name.eq_ignore_ascii_case("connection") {
                head.push_str(&format!("{name}: {value}\r\n"));
            }
        }
        head.push_str("Connection: close\r\n\r\n");
        upstream
            .write_all(head.as_bytes())
            .map_err(|_| unreachable())?;
        // A refusal can arrive before the upload ends; its answer still counts.
        let length = request.content_length();
        let sent = std::io::copy(&mut reader.by_ref().take(length), &mut upstream);
        if sent.is_ok_and(|sent| sent < length) {
            // The browser gave up: end the upload instead of leaving it open.
            let _ = upstream.shutdown(Shutdown::Write);
        }
        let mut answer = BufReader::new(upstream);
        let mut status = String::new();
        match answer.read_line(&mut status) {
            Ok(read) if read > 0 => {}
            _ => return Err(unreachable()),
        }
        // The browser must not reuse a connection that ends with this answer.
        let _ = writer
            .write_all(format!("{}\r\nConnection: close\r\n", status.trim_end()).as_bytes())
            .and_then(|()| std::io::copy(&mut answer, writer).map(|_| ()));
        let _ = writer.shutdown(Shutdown::Both);
        Ok(())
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
        target: target.clone(),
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
    use std::sync::Mutex;

    /// One request as a stub server sees it: its first line and its body.
    pub(crate) fn read_whole(reader: &mut BufReader<TcpStream>) -> Option<(String, Vec<u8>)> {
        let request = read_request(reader)?;
        let mut body = vec![0; request.content_length() as usize];
        reader.read_exact(&mut body).ok()?;
        Some((format!("{} {}", request.method, request.target), body))
    }

    fn front() -> Arc<Front> {
        let assets: Assets = Box::new(|name| {
            let html = || (b"<html>".to_vec(), "text/html".to_string());
            Some(match name {
                "kiosk.html" => (b"cabinet".to_vec(), "text/html".to_string()),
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

    /// A sidecar that records each request and answers with a fixed body.
    fn sidecar(front: &Front) -> Arc<Mutex<Vec<String>>> {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        front.set_sidecar(listener.local_addr().unwrap().port());
        let seen = Arc::new(Mutex::new(Vec::new()));
        let log = seen.clone();
        std::thread::spawn(move || {
            for stream in listener.incoming().flatten() {
                let mut reader = BufReader::new(stream.try_clone().unwrap());
                let request = read_request(&mut reader).unwrap();
                let mut body = vec![0; request.content_length() as usize];
                reader.read_exact(&mut body).unwrap();
                log.lock().unwrap().push(format!(
                    "{} {} host={} origin={} body={}",
                    request.method,
                    request.target,
                    request.header("host").unwrap_or(""),
                    request.header("origin").unwrap_or(""),
                    String::from_utf8_lossy(&body)
                ));
                let mut stream = stream;
                stream
                    .write_all(b"HTTP/1.1 206 Partial Content\r\nContent-Range: bytes 0-3/9\r\nContent-Length: 4\r\n\r\n\x00\xffok")
                    .unwrap();
            }
        });
        seen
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
            assert!(get(&front, path).ends_with("cabinet"), "{path}");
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
    fn unported_requests_reach_the_sidecar_whole_and_bytes_come_back() {
        let front = front();
        assert!(get(&front, "/api/status").starts_with("HTTP/1.1 502"));
        let seen = sidecar(&front);
        let mut stream = TcpStream::connect(("127.0.0.1", front.port)).unwrap();
        stream
            .write_all(b"POST /api/x?a=%20b HTTP/1.1\r\nHost: 127.0.0.1:9\r\nOrigin: http://127.0.0.1:9\r\nContent-Length: 5\r\n\r\nhello")
            .unwrap();
        let mut out = Vec::new();
        stream.read_to_end(&mut out).unwrap();
        assert_eq!(
            seen.lock().unwrap()[0],
            "POST /api/x?a=%20b host=127.0.0.1:9 origin=http://127.0.0.1:9 body=hello"
        );
        let head = String::from_utf8_lossy(&out).into_owned();
        assert!(head.starts_with("HTTP/1.1 206 Partial Content\r\nConnection: close\r\n"));
        assert!(head.contains("Content-Range: bytes 0-3/9"));
        assert!(out.ends_with(b"\x00\xffok"));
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
    fn the_pad_route_says_there_is_no_bridge() {
        let answer = get(&front(), "/api/pad/edges?since=0&wait=250");
        assert!(answer.contains("\"bridge\":false"), "{answer}");
    }

    #[test]
    fn the_status_names_the_rust_updater() {
        let front = front();
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        front.set_sidecar(listener.local_addr().unwrap().port());
        std::thread::spawn(move || {
            for mut stream in listener.incoming().flatten() {
                let mut reader = BufReader::new(stream.try_clone().unwrap());
                let (head, _) = read_whole(&mut reader).unwrap();
                assert_eq!(head, "GET /api/status?fresh=1");
                let body = r#"{"product":"RomMArcade","update":{"current":"python"}}"#;
                let head = format!("HTTP/1.1 200 OK\r\nContent-Length: {}\r\n\r\n", body.len());
                stream
                    .write_all(&[head.as_bytes(), body.as_bytes()].concat())
                    .unwrap();
            }
        });
        let answer = get(&front, "/api/status?fresh=1");
        assert!(answer.contains(r#""product":"RomMArcade""#), "{answer}");
        assert!(answer.contains(r#""failed_update""#), "{answer}");
        assert!(!answer.contains("python"), "{answer}");
    }
}
