//! Linking a machine and a phone (#624), whichever way the machine is played.
//!
//! An arcade cabinet has no keyboard, and a desktop saves typing too, so the
//! setup screen shows a QR code and the RomMArcade app on a phone gives the
//! machine the RomM server address.  While the
//! screen is open, and only then, this module listens on the local network on
//! a random port.  The QR code holds
//! `rommarcade://link?v=1&host=<LAN address>:<port>&key=<one-time key>&name=<machine>&id=<device id>`.
//!
//! The phone sends `POST /link/server` with the key and its server address.
//! The arcade starts RomM's own device pairing with that server and answers
//! with the `user_code`; the phone approves that code with RomM, and the
//! arcade's poll receives a token of its own.  The phone's credentials never
//! reach the arcade.
//!
//! The key is 128 random bits, starts one pairing, and stops working when the
//! screen closes or after ten minutes.  Every path other than `/link/server`
//! and `/link/status` answers 404, requests without the key are refused, and
//! wrong keys are rate limited.
//!
//! The code also carries `manage`, a second secret that never crosses the
//! network: the phone proves it read the code by signing with it, and from
//! then on it signs what it asks of this machine (`phones.rs`).  A machine
//! that is already set up shows a code with `m=1` and its server's address:
//! `POST /link/phone` links the phone and leaves the machine's sign-in alone.

use std::io::{Read, Write};
use std::net::{IpAddr, Ipv4Addr, SocketAddr, TcpListener, TcpStream, UdpSocket};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use serde_json::{json, Value};

use crate::commands::core::{pair_poll_payload, pair_start_payload, CommandError, CoreState};
use crate::phones::{sign, PhoneService};

/// How long a QR code works.
pub const LIFETIME: Duration = Duration::from_secs(10 * 60);
/// Wrong keys allowed before the listener refuses every key for a while.
const MAX_FAILURES: u32 = 5;
const LOCKOUT: Duration = Duration::from_secs(30);
/// The largest request the listener reads: a key and a server address.
const MAX_REQUEST: usize = 16 * 1024;
const READ_TIMEOUT: Duration = Duration::from_secs(5);

/// The setup screen's link session, at most one at a time.
#[derive(Default)]
pub struct LinkService {
    session: Mutex<Option<Arc<Shared>>>,
    /// The phones that may manage this machine.
    pub phones: Arc<PhoneService>,
}

struct Shared {
    key: String,
    /// Read from the screen only: what the phone signs with.
    manage: String,
    /// The machine is set up already; the code only links a phone.
    manage_only: bool,
    phones: Arc<PhoneService>,
    /// Read by the tests that check the port closes.
    #[cfg_attr(not(test), allow(dead_code))]
    port: u16,
    expires: Instant,
    stop: AtomicBool,
    state: Mutex<LinkState>,
}

#[derive(Clone, Debug, Default)]
struct LinkState {
    /// waiting, pairing, linked, denied, expired, failed or closed.
    phase: &'static str,
    /// A pairing started: the key cannot start another.
    used: bool,
    /// The phone that proved it read the code: its id and name.
    phone: Option<(String, String)>,
    server: Option<String>,
    user_code: Option<String>,
    device_code: Option<String>,
    interval: u64,
    next_poll: Option<Instant>,
    user: Option<String>,
    error: Option<String>,
    failures: u32,
    locked_until: Option<Instant>,
}

impl LinkState {
    fn finished(&self) -> bool {
        matches!(
            self.phase,
            "linked" | "denied" | "expired" | "failed" | "closed"
        )
    }
}

impl Shared {
    fn lock(&self) -> std::sync::MutexGuard<'_, LinkState> {
        self.state
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    fn snapshot(&self) -> Value {
        let state = self.lock().clone();
        let left = self.expires.saturating_duration_since(Instant::now());
        json!({
            "phase": state.phase,
            "server": state.server,
            "user_code": state.user_code,
            "user": state.user,
            "phone": state.phone.as_ref().map(|(_, name)| name),
            "error": state.error,
            "expires_in": if state.finished() { 0 } else { left.as_secs() },
        })
    }
}

impl LinkService {
    /// Open the listener and return what the screen shows.
    /// `manage_only` links a phone to a machine that is set up already.
    pub fn open(&self, core: Arc<CoreState>, manage_only: bool) -> Result<Value, CommandError> {
        let host = default_route_address().ok_or_else(|| {
            CommandError::new(
                503,
                "This machine is not on a network, so a phone cannot reach it.",
            )
        })?;
        self.open_as(core, host, LIFETIME, manage_only)
    }

    /// `open` for setup, with the address and lifetime chosen by the caller.
    #[cfg(test)]
    pub fn open_on(
        &self,
        core: Arc<CoreState>,
        host: IpAddr,
        lifetime: Duration,
    ) -> Result<Value, CommandError> {
        self.open_as(core, host, lifetime, false)
    }

    pub fn open_as(
        &self,
        core: Arc<CoreState>,
        host: IpAddr,
        lifetime: Duration,
        manage_only: bool,
    ) -> Result<Value, CommandError> {
        self.close();
        let server = core
            .status
            .config()
            .active_server()
            .and_then(|server| server["url"].as_str().map(str::to_string))
            .filter(|url| !url.is_empty());
        if manage_only && server.is_none() {
            return Err(CommandError::new(
                409,
                "This machine has no RomM server yet. Run setup first.",
            ));
        }
        let listener = TcpListener::bind(SocketAddr::new(IpAddr::V4(Ipv4Addr::UNSPECIFIED), 0))
            .map_err(|error| CommandError::new(500, format!("Could not listen: {error}")))?;
        listener
            .set_nonblocking(true)
            .map_err(|error| CommandError::new(500, format!("Could not listen: {error}")))?;
        let port = listener
            .local_addr()
            .map_err(|error| CommandError::new(500, format!("Could not listen: {error}")))?
            .port();
        let shared = Arc::new(Shared {
            key: random_key(),
            manage: random_key(),
            manage_only,
            phones: self.phones.clone(),
            port,
            expires: Instant::now() + lifetime,
            stop: AtomicBool::new(false),
            state: Mutex::new(LinkState {
                phase: "waiting",
                interval: 5,
                ..LinkState::default()
            }),
        });
        let name = machine_name();
        let address = SocketAddr::new(host, port).to_string();
        let mut url = link_url(&address, &shared.key, &name, &core.device_identifier);
        url.push_str(&format!("&manage={}", shared.manage));
        if let Some(server) = server.filter(|_| manage_only) {
            url.push_str(&format!("&m=1&server={}", quote(&server)));
        }
        let svg = qr_svg(&url)?;
        {
            let shared = shared.clone();
            let name = name.clone();
            std::thread::Builder::new()
                .name("rommarcade-link".into())
                .spawn(move || serve(listener, &shared, &core, &name))
                .map_err(|error| CommandError::new(500, error.to_string()))?;
        }
        *self.slot() = Some(shared.clone());
        Ok(json!({
            "url": url,
            "qr_svg": svg,
            "address": address,
            "port": port,
            "name": name,
            "expires_in": lifetime.as_secs(),
            "state": shared.snapshot(),
        }))
    }

    /// Where the open session stands; `closed` without one.
    pub fn status(&self) -> Value {
        match self.slot().as_ref() {
            Some(shared) => shared.snapshot(),
            None => json!({"phase": "closed"}),
        }
    }

    /// Stop listening.  The listener thread drops the port within a tick.
    pub fn close(&self) -> Value {
        if let Some(shared) = self.slot().take() {
            shared.stop.store(true, Ordering::SeqCst);
            let mut state = shared.lock();
            if !state.finished() {
                state.phase = "closed";
            }
        }
        json!({"ok": true})
    }

    fn slot(&self) -> std::sync::MutexGuard<'_, Option<Arc<Shared>>> {
        self.session
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    #[cfg(test)]
    fn port(&self) -> Option<u16> {
        self.slot().as_ref().map(|shared| shared.port)
    }
}

/// The listener loop: answer requests, poll RomM while a pairing waits, and
/// return (dropping the socket) once the session is over.
fn serve(listener: TcpListener, shared: &Shared, core: &Arc<CoreState>, name: &str) {
    loop {
        if shared.stop.load(Ordering::SeqCst) {
            break;
        }
        if Instant::now() >= shared.expires {
            let mut state = shared.lock();
            if !state.finished() {
                state.phase = "expired";
            }
            break;
        }
        if shared.lock().finished() {
            break;
        }
        match listener.accept() {
            Ok((stream, _)) => handle(stream, shared, core, name),
            Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => {
                poll(shared, core);
                std::thread::sleep(Duration::from_millis(100));
            }
            Err(_) => std::thread::sleep(Duration::from_millis(100)),
        }
    }
    // A code nobody finished leaves no port open behind it.
    shared.phones.stop_if_unused(core);
}

/// Ask RomM whether the phone approved the pairing yet.
fn poll(shared: &Shared, core: &CoreState) {
    let device_code = {
        let state = shared.lock();
        match (&state.device_code, state.next_poll) {
            (Some(code), Some(when)) if Instant::now() >= when && state.phase == "pairing" => {
                code.clone()
            }
            _ => return,
        }
    };
    let result = pair_poll_payload(core, &json!({"device_code": device_code}));
    if matches!(&result, Ok(answer) if answer["status"] == "approved") {
        let phone = shared.lock().phone.clone();
        if let Some((id, name)) = phone {
            if let Err(error) = shared.phones.add(core, &id, &name, &shared.manage) {
                println!("rommarcade: could not save the phone: {}", error.error);
            }
        }
    }
    let mut state = shared.lock();
    if state.phase != "pairing" {
        return;
    }
    match result {
        Ok(answer) => match answer.get("status").and_then(Value::as_str) {
            Some("approved") => {
                state.phase = "linked";
                state.user = answer
                    .pointer("/user/username")
                    .and_then(Value::as_str)
                    .map(str::to_string);
            }
            Some("denied") => state.phase = "denied",
            Some("expired") => state.phase = "expired",
            _ => {}
        },
        Err(error) if error.status == 400 => {
            state.phase = "failed";
            state.error = Some(error.error);
        }
        // A network blip: keep waiting.
        Err(_) => {}
    }
    let wait = if state.interval == 0 {
        5
    } else {
        state.interval
    };
    state.next_poll = Some(Instant::now() + Duration::from_secs(wait));
}

pub(crate) struct Request {
    pub method: String,
    pub path: String,
    query: String,
    pub body: Vec<u8>,
}

pub(crate) fn read_request(stream: &mut TcpStream) -> Option<Request> {
    let mut buffer = Vec::new();
    let mut chunk = [0u8; 4096];
    let end = loop {
        if let Some(end) = buffer.windows(4).position(|window| window == b"\r\n\r\n") {
            break end;
        }
        if buffer.len() > MAX_REQUEST {
            return None;
        }
        let read = stream.read(&mut chunk).ok()?;
        if read == 0 {
            return None;
        }
        buffer.extend_from_slice(&chunk[..read]);
    };
    let head = String::from_utf8_lossy(&buffer[..end]).to_string();
    let mut lines = head.lines();
    let mut first = lines.next()?.split(' ');
    let method = first.next()?.to_string();
    let target = first.next()?.to_string();
    let mut length = 0usize;
    for line in lines {
        if let Some((name, value)) = line.split_once(':') {
            if name.trim().eq_ignore_ascii_case("content-length") {
                length = value.trim().parse().ok()?;
            }
        }
    }
    if length > MAX_REQUEST {
        return None;
    }
    let mut body = buffer[end + 4..].to_vec();
    while body.len() < length {
        let read = stream.read(&mut chunk).ok()?;
        if read == 0 {
            return None;
        }
        body.extend_from_slice(&chunk[..read]);
    }
    body.truncate(length);
    let (path, query) = match target.split_once('?') {
        Some((path, query)) => (path.to_string(), query.to_string()),
        None => (target, String::new()),
    };
    Some(Request {
        method,
        path,
        query,
        body,
    })
}

pub(crate) fn respond(stream: &mut TcpStream, status: u16, body: &Value) {
    let reason = match status {
        200 => "OK",
        400 => "Bad Request",
        403 => "Forbidden",
        404 => "Not Found",
        409 => "Conflict",
        410 => "Gone",
        429 => "Too Many Requests",
        _ => "Error",
    };
    let text = body.to_string();
    let response = format!(
        "HTTP/1.1 {status} {reason}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n{text}",
        text.len()
    );
    let _ = stream.write_all(response.as_bytes());
    let _ = stream.flush();
}

fn refuse(stream: &mut TcpStream, status: u16, code: &str, message: &str) {
    respond(stream, status, &json!({"error": code, "message": message}));
}

fn handle(mut stream: TcpStream, shared: &Shared, core: &Arc<CoreState>, name: &str) {
    let _ = stream.set_nonblocking(false);
    let _ = stream.set_read_timeout(Some(READ_TIMEOUT));
    let _ = stream.set_write_timeout(Some(READ_TIMEOUT));
    let Some(request) = read_request(&mut stream) else {
        return refuse(&mut stream, 400, "bad_request", "Not a request.");
    };
    let route = (request.method.as_str(), request.path.as_str());
    let key = match route {
        ("POST", "/link/server" | "/link/phone") => serde_json::from_slice::<Value>(&request.body)
            .ok()
            .and_then(|body| body.get("key").and_then(Value::as_str).map(str::to_string)),
        ("GET", "/link/status") => crate::domain::deeplink::query_values(&request.query)
            .get("key")
            .cloned(),
        _ => return refuse(&mut stream, 404, "not_found", "Not found."),
    };
    if let Err((status, code, message)) = check_key(shared, key.as_deref()) {
        return refuse(&mut stream, status, code, message);
    }
    if route.1 == "/link/status" {
        return respond(&mut stream, 200, &shared.snapshot());
    }
    let body: Value = serde_json::from_slice(&request.body).unwrap_or(Value::Null);
    // The app before companion mode sends no phone: it still sets up the
    // machine, and cannot manage it.
    let phone = match read_phone(shared, &body) {
        Ok(phone) => phone,
        Err(()) => {
            return refuse(
                &mut stream,
                403,
                "bad_key",
                "That code is not this machine's.",
            )
        }
    };
    if (route.1 == "/link/phone") != shared.manage_only {
        return refuse(
            &mut stream,
            409,
            "other_code",
            "Update RomMArcade on the phone, then scan the code again.",
        );
    }
    if shared.manage_only {
        return link_phone(&mut stream, shared, core, name, phone);
    }
    let server = body
        .get("server")
        .and_then(Value::as_str)
        .map(str::trim)
        .unwrap_or("");
    if server.is_empty() {
        return refuse(
            &mut stream,
            400,
            "bad_request",
            "A RomM server address is required.",
        );
    }
    if shared.lock().used {
        return refuse(
            &mut stream,
            409,
            "used",
            "This code was already used. Scan the new code on the machine.",
        );
    }
    // The key is spent once a pairing starts; a server that cannot be
    // reached leaves it usable so the phone can try again.
    match pair_start_payload(core, &json!({"url": server, "name": name})) {
        Ok(pair) => {
            let interval = pair.get("interval").and_then(Value::as_u64).unwrap_or(5);
            let user_code = pair
                .get("user_code")
                .and_then(Value::as_str)
                .map(str::to_string);
            let manage_port = phone.as_ref().and_then(|_| shared.phones.start(core).ok());
            {
                let mut state = shared.lock();
                state.used = true;
                state.phone = phone;
                state.phase = "pairing";
                state.server = Some(
                    pair.get("server")
                        .and_then(Value::as_str)
                        .unwrap_or(server)
                        .to_string(),
                );
                state.user_code = user_code.clone();
                state.device_code = pair
                    .get("device_code")
                    .and_then(Value::as_str)
                    .map(str::to_string);
                state.interval = interval.max(1);
                state.next_poll = Some(Instant::now() + Duration::from_secs(state.interval));
            }
            respond(
                &mut stream,
                200,
                &json!({
                    "user_code": user_code,
                    "device_identifier": core.device_identifier,
                    "name": name,
                    "manage_port": manage_port,
                    "expires_in": pair.get("expires_in").cloned().unwrap_or(Value::Null),
                }),
            );
        }
        Err(error) => respond(
            &mut stream,
            502,
            &json!({"error": "server_unreachable", "message": error.error}),
        ),
    }
}

/// The phone in a request, once its proof shows it read the code.  `None` when
/// the request names no phone.
fn read_phone(shared: &Shared, body: &Value) -> Result<Option<(String, String)>, ()> {
    let text = |key: &str| body["phone"][key].as_str().unwrap_or("").trim().to_string();
    if body.get("phone").is_none() {
        return Ok(None);
    }
    let (id, name) = (text("id"), text("name"));
    let proof = body["proof"].as_str().unwrap_or("");
    let expected = link_proof(&shared.manage, &shared.key, &id, &name);
    if id.is_empty() || !same_key(proof, &expected) {
        return Err(());
    }
    Ok(Some((id, name)))
}

/// What a phone sends to show it read `manage` from the screen.
fn link_proof(manage: &str, key: &str, id: &str, name: &str) -> String {
    sign(manage, &["link", key, id, name])
}

/// `POST /link/phone`: this machine is signed in already, so scanning the code
/// on its screen is all it takes.
fn link_phone(
    stream: &mut TcpStream,
    shared: &Shared,
    core: &Arc<CoreState>,
    name: &str,
    phone: Option<(String, String)>,
) {
    let Some((id, phone_name)) = phone else {
        return refuse(stream, 400, "bad_request", "A phone is required.");
    };
    let linked = shared.phones.start(core).and_then(|port| {
        shared
            .phones
            .add(core, &id, &phone_name, &shared.manage)
            .map(|()| port)
    });
    match linked {
        Ok(port) => {
            {
                let mut state = shared.lock();
                state.used = true;
                state.phone = Some((id, phone_name));
                state.phase = "linked";
            }
            respond(
                stream,
                200,
                &json!({
                    "device_identifier": core.device_identifier,
                    "name": name,
                    "manage_port": port,
                }),
            );
        }
        Err(error) => refuse(stream, 500, "failed", &error.error),
    }
}

/// Refuse a missing, wrong or expired key; rate limit wrong ones.
fn check_key(shared: &Shared, key: Option<&str>) -> Result<(), (u16, &'static str, &'static str)> {
    let now = Instant::now();
    let mut state = shared.lock();
    if state.locked_until.is_some_and(|until| now < until) {
        return Err((
            429,
            "too_many_attempts",
            "Too many wrong codes. Wait a moment.",
        ));
    }
    let good = key.is_some_and(|key| same_key(key, &shared.key));
    if !good {
        state.failures += 1;
        if state.failures >= MAX_FAILURES {
            state.failures = 0;
            state.locked_until = Some(now + LOCKOUT);
        }
        return Err((403, "bad_key", "That code is not this machine's."));
    }
    if now >= shared.expires || matches!(state.phase, "expired" | "closed") {
        return Err((410, "expired", "This code expired. Scan the new one."));
    }
    Ok(())
}

/// A comparison that takes the same time wherever the keys differ.
pub(crate) fn same_key(given: &str, expected: &str) -> bool {
    let (given, expected) = (given.as_bytes(), expected.as_bytes());
    if given.len() != expected.len() {
        return false;
    }
    given
        .iter()
        .zip(expected)
        .fold(0u8, |acc, (a, b)| acc | (a ^ b))
        == 0
}

pub(crate) fn random_key() -> String {
    let mut bytes = [0u8; 16];
    getrandom::fill(&mut bytes).expect("the OS gives random bytes");
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}

fn quote(text: &str) -> String {
    let mut out = String::new();
    for byte in text.bytes() {
        match byte {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => {
                out.push(byte as char)
            }
            _ => out.push_str(&format!("%{byte:02X}")),
        }
    }
    out
}

/// The URL the QR code holds.
pub fn link_url(address: &str, key: &str, name: &str, id: &str) -> String {
    format!(
        "rommarcade://link?v=1&host={}&key={key}&name={}&id={}",
        quote(address),
        quote(name),
        quote(id)
    )
}

fn qr_svg(text: &str) -> Result<String, CommandError> {
    use qrcode::render::svg;
    let code = qrcode::QrCode::new(text.as_bytes())
        .map_err(|error| CommandError::new(500, format!("Could not draw the QR code: {error}")))?;
    Ok(code
        .render::<svg::Color<'_>>()
        .min_dimensions(256, 256)
        .quiet_zone(true)
        .dark_color(svg::Color("#000000"))
        .light_color(svg::Color("#ffffff"))
        .build())
}

/// The address of the default route: the one a phone on the same network
/// reaches.  Connecting a UDP socket sends nothing; it only picks the route.
pub fn default_route_address() -> Option<IpAddr> {
    let socket = UdpSocket::bind("0.0.0.0:0").ok()?;
    socket.connect("192.0.2.1:9").ok()?;
    let address = socket.local_addr().ok()?.ip();
    (!address.is_loopback() && !address.is_unspecified()).then_some(address)
}

/// The name this machine goes by on the network.
pub fn machine_name() -> String {
    let from_env = ["HOSTNAME", "COMPUTERNAME"].map(|key| std::env::var(key).ok());
    from_env
        .into_iter()
        .flatten()
        .chain(system_name())
        // A Mac adds what its network calls it by.
        .map(|name| name.trim().trim_end_matches(".local").to_string())
        .find(|name| !name.is_empty())
        .unwrap_or_else(|| "RomMArcade".to_string())
}

#[cfg(unix)]
fn system_name() -> Option<String> {
    let mut name = [0u8; 256];
    let read = unsafe { libc::gethostname(name.as_mut_ptr().cast(), name.len()) } == 0;
    let end = name.iter().position(|byte| *byte == 0)?;
    read.then(|| String::from_utf8_lossy(&name[..end]).into_owned())
}

/// Windows has it in the environment.
#[cfg(not(unix))]
fn system_name() -> Option<String> {
    None
}

// -- the phone's side -------------------------------------------------------

/// A parsed `rommarcade://link` URL.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct LinkTarget {
    pub host: String,
    pub key: String,
    pub name: String,
    pub id: String,
    /// What the phone signs with; empty from a machine before companion mode.
    pub manage: String,
    /// The machine is set up already; only the phone is linked.
    pub manage_only: bool,
    /// The set-up machine's RomM address.
    pub server: String,
}

/// Read the QR code's URL.
pub fn parse_link(raw: &str) -> Result<LinkTarget, String> {
    let text = raw.trim();
    let rest = text
        .strip_prefix("rommarcade://link")
        .or_else(|| text.strip_prefix("rommarcade:link"))
        .ok_or_else(|| "This is not a RomMArcade code.".to_string())?;
    let query = rest.trim_start_matches('/').trim_start_matches('?');
    let values = crate::domain::deeplink::query_values(query);
    let get = |key: &str| values.get(key).cloned().unwrap_or_default();
    if get("v") != "1" {
        return Err("This setup code is from a different version of RomMArcade.".to_string());
    }
    let target = LinkTarget {
        host: get("host"),
        key: get("key"),
        name: get("name"),
        id: get("id"),
        manage: get("manage"),
        manage_only: get("m") == "1",
        server: get("server"),
    };
    if target.host.parse::<SocketAddr>().is_err()
        || target.key.len() != 32
        || target.id.is_empty()
        || !matches!(target.manage.len(), 0 | 32)
        || (target.manage_only && target.manage.is_empty())
    {
        return Err("This setup code is incomplete. Scan it again.".to_string());
    }
    Ok(target)
}

/// Send the phone's RomM address to the machine; its answer carries the
/// `user_code` to approve.
pub fn send_server(
    target: &LinkTarget,
    server: &str,
    phone: (&str, &str),
) -> Result<Value, CommandError> {
    post(target, "/link/server", json!({"server": server}), phone)
}

/// Link this phone to a machine that is set up already.
pub fn send_phone(target: &LinkTarget, phone: (&str, &str)) -> Result<Value, CommandError> {
    post(target, "/link/phone", json!({}), phone)
}

fn post(
    target: &LinkTarget,
    path: &str,
    mut body: Value,
    (id, phone): (&str, &str),
) -> Result<Value, CommandError> {
    body["key"] = json!(target.key);
    if !target.manage.is_empty() {
        body["phone"] = json!({"id": id, "name": phone});
        body["proof"] = json!(link_proof(&target.manage, &target.key, id, phone));
    }
    let name = if target.name.is_empty() {
        "the machine"
    } else {
        target.name.as_str()
    };
    let unreachable = || {
        let mut error = CommandError::new(
            504,
            format!(
                "Can't reach {name}. Make sure your phone is on the same network and the code is still on its screen."
            ),
        );
        error.extra.insert("code".into(), json!("unreachable"));
        error
    };
    let client = reqwest::blocking::Client::builder()
        .connect_timeout(Duration::from_secs(5))
        .timeout(Duration::from_secs(30))
        .build()
        .map_err(|error| CommandError::new(500, error.to_string()))?;
    let response = client
        .post(format!("http://{}{path}", target.host))
        .json(&body)
        .send()
        .map_err(|_| unreachable())?;
    let status = response.status().as_u16();
    let body: Value = response.json().unwrap_or(Value::Null);
    if status == 200 {
        return Ok(body);
    }
    let code = body
        .get("error")
        .and_then(Value::as_str)
        .unwrap_or("failed")
        .to_string();
    let message = match code.as_str() {
        "expired" => "This code expired. Show a new one on the machine, then scan it.".into(),
        "used" => "This code was already used. Show a new one on the machine, then scan it.".into(),
        "bad_key" => "The machine did not accept this code. Scan it again.".into(),
        _ => body
            .get("message")
            .and_then(Value::as_str)
            .unwrap_or("The machine refused the request.")
            .to_string(),
    };
    let mut error = CommandError::new(status, message);
    error.extra.insert("code".into(), json!(code));
    Err(error)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::commands::core::tests::{core_for, stub_log};

    const PHONE: (&str, &str) = ("phone-1", "Pixel");

    fn tempdir() -> std::path::PathBuf {
        let dir = std::env::temp_dir().join(format!("rommarcade-link-{}", random_key()));
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn open(service: &LinkService, romm: &str, lifetime: Duration) -> (Value, LinkTarget) {
        let core = Arc::new(core_for(&tempdir(), romm));
        let opened = service
            .open_on(core, IpAddr::V4(Ipv4Addr::LOCALHOST), lifetime)
            .unwrap();
        let target = parse_link(opened["url"].as_str().unwrap()).unwrap();
        (opened, target)
    }

    fn raw(port: u16, request: &str) -> String {
        let mut stream = TcpStream::connect(("127.0.0.1", port)).unwrap();
        stream.write_all(request.as_bytes()).unwrap();
        let mut answer = String::new();
        let _ = stream.read_to_string(&mut answer);
        answer
    }

    fn code_of(error: &CommandError) -> &str {
        error.extra["code"].as_str().unwrap()
    }

    fn init_answer() -> (u16, Value) {
        (
            200,
            json!({"device_code": "dc1", "user_code": "WXYZ-1234", "expires_in": 600, "interval": 1}),
        )
    }

    /// A desktop session has no HOSTNAME, and every machine used to be called
    /// RomMArcade in RomM because of it.
    #[cfg(unix)]
    #[test]
    fn the_system_knows_this_machines_name() {
        let name = system_name().unwrap();
        assert!(!name.is_empty() && !name.contains('\0'), "{name:?}");
    }

    #[test]
    fn the_qr_url_carries_the_address_key_name_and_id() {
        let service = LinkService::default();
        let (opened, target) = open(&service, "http://127.0.0.1:9", LIFETIME);
        let port = opened["port"].as_u64().unwrap();
        assert_eq!(target.host, format!("127.0.0.1:{port}"));
        assert_eq!(target.key.len(), 32);
        assert!(!target.id.is_empty());
        assert!(opened["qr_svg"].as_str().unwrap().starts_with("<?xml"));
        assert_eq!(opened["state"]["phase"], json!("waiting"));
        service.close();
    }

    #[test]
    fn link_urls_round_trip_and_bad_ones_are_refused() {
        let url = link_url(
            "192.168.1.5:41234",
            &"a".repeat(32),
            "Living room cabinet",
            "id-1",
        );
        assert!(url.contains("name=Living%20room%20cabinet"));
        let target = parse_link(&url).unwrap();
        assert_eq!(target.name, "Living room cabinet");
        assert_eq!(target.host, "192.168.1.5:41234");
        assert!(parse_link("rommarcade://open?rom=1").is_err());
        assert!(parse_link(&url.replace("v=1", "v=2")).is_err());
        assert!(parse_link(&url.replace(&"a".repeat(32), "short")).is_err());
    }

    #[test]
    fn the_phone_starts_a_pairing_and_the_key_works_once() {
        let (romm, seen) = stub_log(vec![
            init_answer(),
            (400, json!({"detail": "authorization_pending"})),
        ]);
        let service = LinkService::default();
        let (_, target) = open(&service, &romm, LIFETIME);
        let answer = send_server(&target, &romm, PHONE).unwrap();
        assert_eq!(answer["user_code"], json!("WXYZ-1234"));
        assert_eq!(answer["device_identifier"], json!(target.id));
        assert!(seen.lock().unwrap()[0].starts_with("POST /api/auth/device/init"));
        assert_eq!(service.status()["phase"], json!("pairing"));
        assert_eq!(service.status()["user_code"], json!("WXYZ-1234"));
        let again = send_server(&target, &romm, PHONE).unwrap_err();
        assert_eq!(again.status, 409);
        assert_eq!(code_of(&again), "used");
        service.close();
    }

    #[test]
    fn an_unreachable_server_leaves_the_key_usable() {
        let service = LinkService::default();
        let (_, target) = open(&service, "http://127.0.0.1:9", LIFETIME);
        let failed = send_server(&target, "http://127.0.0.1:9", PHONE).unwrap_err();
        assert_eq!(failed.status, 502);
        assert_eq!(service.status()["phase"], json!("waiting"));
        let (romm, _) = stub_log(vec![init_answer()]);
        assert!(send_server(&target, &romm, PHONE).is_ok());
        service.close();
    }

    #[test]
    fn wrong_keys_are_refused_then_rate_limited() {
        let service = LinkService::default();
        let (_, target) = open(&service, "http://127.0.0.1:9", LIFETIME);
        let wrong = LinkTarget {
            key: "0".repeat(32),
            ..target.clone()
        };
        for _ in 0..MAX_FAILURES {
            let error = send_server(&wrong, "http://romm", PHONE).unwrap_err();
            assert_eq!(error.status, 403);
            assert_eq!(code_of(&error), "bad_key");
        }
        // Locked out now, even with the right key.
        let locked = send_server(&target, "http://romm", PHONE).unwrap_err();
        assert_eq!(locked.status, 429);
        service.close();
    }

    #[test]
    fn an_expired_key_is_refused_and_the_port_closes() {
        let service = LinkService::default();
        let (opened, target) = open(&service, "http://127.0.0.1:9", Duration::from_millis(300));
        std::thread::sleep(Duration::from_millis(600));
        let port = opened["port"].as_u64().unwrap() as u16;
        assert_eq!(service.status()["phase"], json!("expired"));
        assert!(TcpStream::connect(("127.0.0.1", port)).is_err());
        assert_eq!(
            code_of(&send_server(&target, "http://romm", PHONE).unwrap_err()),
            "unreachable"
        );
    }

    #[test]
    fn closing_the_screen_closes_the_port() {
        let service = LinkService::default();
        let _ = open(&service, "http://127.0.0.1:9", LIFETIME);
        let port = service.port().unwrap();
        assert!(TcpStream::connect(("127.0.0.1", port)).is_ok());
        service.close();
        std::thread::sleep(Duration::from_millis(400));
        assert!(TcpStream::connect(("127.0.0.1", port)).is_err());
        assert_eq!(service.status()["phase"], json!("closed"));
    }

    #[test]
    fn other_paths_answer_404_and_status_needs_the_key() {
        let service = LinkService::default();
        let (_, target) = open(&service, "http://127.0.0.1:9", LIFETIME);
        let port = service.port().unwrap();
        let answer = raw(port, "GET / HTTP/1.1\r\nHost: x\r\n\r\n");
        assert!(answer.starts_with("HTTP/1.1 404"), "{answer}");
        let answer = raw(port, "GET /link/server HTTP/1.1\r\nHost: x\r\n\r\n");
        assert!(answer.starts_with("HTTP/1.1 404"), "{answer}");
        let answer = raw(port, "GET /link/status HTTP/1.1\r\nHost: x\r\n\r\n");
        assert!(answer.starts_with("HTTP/1.1 403"), "{answer}");
        let request = format!(
            "GET /link/status?key={} HTTP/1.1\r\nHost: x\r\n\r\n",
            target.key
        );
        let answer = raw(port, &request);
        assert!(answer.starts_with("HTTP/1.1 200"), "{answer}");
        assert!(answer.contains("\"phase\":\"waiting\""));
        service.close();
    }

    #[test]
    fn an_approved_pairing_links_the_arcade_with_its_own_token() {
        let (romm, seen) = stub_log(vec![
            init_answer(),
            (
                200,
                json!({"access_token": "rmm_arcade", "device_id": "dev1"}),
            ),
            (200, json!({"id": 1, "username": "james"})),
        ]);
        let service = LinkService::default();
        let core = Arc::new(core_for(&tempdir(), "http://127.0.0.1:9"));
        let opened = service
            .open_on(core.clone(), IpAddr::V4(Ipv4Addr::LOCALHOST), LIFETIME)
            .unwrap();
        let target = parse_link(opened["url"].as_str().unwrap()).unwrap();
        send_server(&target, &romm, PHONE).unwrap();
        let deadline = Instant::now() + Duration::from_secs(5);
        while service.status()["phase"] == json!("pairing") && Instant::now() < deadline {
            std::thread::sleep(Duration::from_millis(100));
        }
        let status = service.status();
        assert_eq!(
            status["phase"],
            json!("linked"),
            "{status} {:?}",
            seen.lock()
        );
        assert_eq!(status["user"], json!("james"));
        let active = core.status.config().active_server().unwrap();
        assert_eq!(active["auth"]["token"], json!("rmm_arcade"));
        // The phone that set it up may manage it.
        let phones = service.phones.list(&core);
        assert_eq!(phones["phones"][0]["name"], json!("Pixel"));
        // Linked: the listener is done with the port.
        std::thread::sleep(Duration::from_millis(300));
        assert!(
            TcpStream::connect(("127.0.0.1", opened["port"].as_u64().unwrap() as u16)).is_err()
        );
    }

    #[test]
    fn a_declined_pairing_says_so() {
        let (romm, _) = stub_log(vec![
            init_answer(),
            (400, json!({"detail": "access_denied"})),
        ]);
        let service = LinkService::default();
        let (_, target) = open(&service, &romm, LIFETIME);
        send_server(&target, &romm, PHONE).unwrap();
        let deadline = Instant::now() + Duration::from_secs(5);
        while service.status()["phase"] == json!("pairing") && Instant::now() < deadline {
            std::thread::sleep(Duration::from_millis(100));
        }
        assert_eq!(service.status()["phase"], json!("denied"));
    }
}

// -- commands ----------------------------------------------------------------

#[tauri::command]
pub fn core_link_open(
    core: tauri::State<'_, Arc<CoreState>>,
    link: tauri::State<'_, Arc<LinkService>>,
    manage: Option<bool>,
) -> Result<Value, CommandError> {
    link.open(core.inner().clone(), manage.unwrap_or(false))
}

#[tauri::command]
pub fn core_link_status(link: tauri::State<'_, Arc<LinkService>>) -> Value {
    link.status()
}

#[tauri::command]
pub fn core_link_close(link: tauri::State<'_, Arc<LinkService>>) -> Value {
    link.close()
}
