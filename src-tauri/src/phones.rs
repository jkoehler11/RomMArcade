//! Managing this machine from a linked phone (companion mode, #627).
//!
//! The machine half: once a phone is linked (`link.rs`), this listens on the
//! local network and answers what the phone asks about this machine's games.
//! It listens only while a phone is linked, so a machine nobody linked opens
//! no port.  The phone half, `ask`, is at the bottom.
//!
//! **Who may ask.** Linking shows the phone a 128-bit secret in the QR code;
//! it never crosses the network.  A request is signed with it (HMAC-SHA256)
//! over a nonce this machine gave out a moment before and takes once, so a
//! request can be neither forged nor replayed.  The answer is signed over the
//! same nonce, so the phone knows this machine sent it.  Requests are signed,
//! not hidden: somebody on the network can read which games are listed.
//!
//! **What they may ask.** `answer` has the list: see this machine's games and
//! downloads, install and uninstall a game, cancel a download, unlink, and
//! `call`, which plays a game and looks after saves, emulators and BIOS files
//! (`commands/remote.rs`).  The kiosk PIN is not asked for again: showing the
//! code needed it.
//!
//! **Finding the machine.** Its address can change, so a phone that gets no
//! answer asks the network for the machine's id by broadcast.  Whoever replies
//! still has to sign.

use std::collections::VecDeque;
use std::io::ErrorKind;
use std::net::{IpAddr, Ipv4Addr, SocketAddr, TcpListener, TcpStream, UdpSocket};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex, MutexGuard, PoisonError};
use std::time::{Duration, Instant};

use hmac::{Hmac, Mac};
use serde_json::{json, Value};
use sha2::Sha256;

use crate::commands::core::{
    active_client, downloads_cancel_payload, downloads_clear_payload, downloads_list_payload,
    installs_payload, int_of, CommandError, CoreState,
};
use crate::commands::installs::{install_from, uninstall_from};
use crate::commands::remote;
use crate::link::{
    default_route_address, machine_name, random_key, read_request, respond, same_key,
};

/// The port a machine listens on, for requests (TCP) and the search (UDP).
/// Another free port is used when it is taken.
pub const PORT: u16 = 27846;
const NONCE_LIFE: Duration = Duration::from_secs(60);
const MAX_NONCES: usize = 256;
const MAX_CONNECTIONS: usize = 16;
const IO_TIMEOUT: Duration = Duration::from_secs(5);

fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

/// HMAC-SHA256 over the parts, each with its length, so no two lists of parts
/// sign alike.
pub fn sign(secret: &str, parts: &[&str]) -> String {
    let mut mac =
        Hmac::<Sha256>::new_from_slice(secret.as_bytes()).expect("HMAC takes a key of any length");
    for part in parts {
        mac.update(&(part.len() as u64).to_be_bytes());
        mac.update(part.as_bytes());
    }
    let bytes = mac.finalize().into_bytes();
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}

/// Write a file that holds secrets: whole or not at all, for this user only.
pub fn write_private(path: &Path, text: &str) -> std::io::Result<()> {
    use std::io::Write;
    if let Some(folder) = path.parent() {
        std::fs::create_dir_all(folder)?;
    }
    let temp = path.with_extension("json.tmp");
    let _ = std::fs::remove_file(&temp);
    let mut options = std::fs::OpenOptions::new();
    options.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    options.open(&temp)?.write_all(text.as_bytes())?;
    std::fs::rename(&temp, path)
}

struct Running {
    port: u16,
    stop: Arc<AtomicBool>,
}

#[derive(Default)]
pub struct PhoneService {
    running: Mutex<Option<Running>>,
    nonces: Mutex<VecDeque<(String, Instant)>>,
    connections: AtomicUsize,
    /// One writer of `phones.json` at a time.
    store: Mutex<()>,
    /// What phones did here, for this machine's window to say once.
    notices: Mutex<Vec<Value>>,
}

fn store_path(core: &CoreState) -> PathBuf {
    core.status.config().path().with_file_name("phones.json")
}

fn load(core: &CoreState) -> Vec<Value> {
    std::fs::read_to_string(store_path(core))
        .ok()
        .and_then(|text| serde_json::from_str::<Value>(&text).ok())
        .and_then(|data| data["phones"].as_array().cloned())
        .unwrap_or_default()
}

fn save(core: &CoreState, phones: &[Value]) -> Result<(), CommandError> {
    let text = serde_json::to_string_pretty(&json!({"phones": phones})).unwrap_or_default();
    write_private(&store_path(core), &text)
        .map_err(|error| CommandError::new(500, format!("Could not save the phone: {error}")))
}

impl PhoneService {
    /// The linked phones, without their secrets.
    pub fn list(&self, core: &CoreState) -> Value {
        let phones: Vec<Value> = load(core)
            .into_iter()
            .map(|phone| {
                json!({
                    "id": phone["id"],
                    "name": phone["name"],
                    "linked_at": phone["linked_at"],
                })
            })
            .collect();
        json!({"phones": phones})
    }

    /// What phones did since the window last asked.
    pub fn take_notices(&self) -> Vec<Value> {
        std::mem::take(&mut *lock(&self.notices))
    }

    fn notice(&self, action: &str, phone: &str, game: &str) {
        let mut notices = lock(&self.notices);
        // A hidden window does not ask: keep only the latest few for it.
        if notices.len() >= 5 {
            notices.remove(0);
        }
        notices.push(json!({"action": action, "phone": phone, "game": game}));
    }

    /// Let a phone manage this machine.  Linking it again replaces its secret.
    pub fn add(
        &self,
        core: &CoreState,
        id: &str,
        name: &str,
        secret: &str,
    ) -> Result<(), CommandError> {
        let _guard = lock(&self.store);
        let mut phones = load(core);
        phones.retain(|phone| phone["id"] != json!(id));
        phones.push(json!({
            "id": id,
            "name": if name.is_empty() { "Phone" } else { name },
            "secret": secret,
            "linked_at": crate::domain::config::now_utc_iso(),
        }));
        save(core, &phones)
    }

    /// Unlink a phone; the port closes with the last one.
    pub fn forget(&self, core: &CoreState, id: &str) -> Result<Value, CommandError> {
        {
            let _guard = lock(&self.store);
            let mut phones = load(core);
            phones.retain(|phone| phone["id"] != json!(id));
            save(core, &phones)?;
        }
        self.stop_if_unused(core);
        Ok(self.list(core))
    }

    /// At launch: listen if a phone is linked.
    pub fn resume(self: &Arc<Self>, core: &Arc<CoreState>) {
        if load(core).is_empty() {
            return;
        }
        match self.start(core) {
            Ok(port) => {
                println!("rommarcade: linked phones can manage this machine on port {port}")
            }
            Err(error) => println!("rommarcade: phones: {}", error.error),
        }
    }

    pub fn stop_if_unused(&self, core: &CoreState) {
        if load(core).is_empty() {
            if let Some(running) = lock(&self.running).take() {
                running.stop.store(true, Ordering::SeqCst);
            }
        }
    }

    /// Listen, and answer the port.  Listening already is not an error.
    pub fn start(self: &Arc<Self>, core: &Arc<CoreState>) -> Result<u16, CommandError> {
        // The tests run side by side, each on a port of its own.
        self.start_on(core, if cfg!(test) { 0 } else { PORT })
    }

    fn start_on(self: &Arc<Self>, core: &Arc<CoreState>, wanted: u16) -> Result<u16, CommandError> {
        let mut running = lock(&self.running);
        if let Some(running) = running.as_ref() {
            return Ok(running.port);
        }
        let failed = |error: std::io::Error| {
            CommandError::new(500, format!("Could not listen for phones: {error}"))
        };
        let any = |port| SocketAddr::new(IpAddr::V4(Ipv4Addr::UNSPECIFIED), port);
        let listener = TcpListener::bind(any(wanted))
            .or_else(|_| TcpListener::bind(any(0)))
            .map_err(failed)?;
        listener.set_nonblocking(true).map_err(failed)?;
        let port = listener.local_addr().map_err(failed)?.port();
        let stop = Arc::new(AtomicBool::new(false));
        {
            let (service, core, stop) = (self.clone(), core.clone(), stop.clone());
            std::thread::Builder::new()
                .name("rommarcade-phones".into())
                .spawn(move || service.serve(listener, &core, &stop))
                .map_err(failed)?;
        }
        if wanted != 0 {
            let (id, stop) = (core.device_identifier.clone(), stop.clone());
            match UdpSocket::bind(any(wanted)) {
                Ok(socket) => {
                    let _ = std::thread::Builder::new()
                        .name("rommarcade-find".into())
                        .spawn(move || serve_search(&socket, &id, port, &stop));
                }
                // Phones still reach the address they know.
                Err(error) => {
                    println!("rommarcade: phones cannot search for this machine: {error}")
                }
            }
        }
        *running = Some(Running { port, stop });
        Ok(port)
    }

    fn serve(self: &Arc<Self>, listener: TcpListener, core: &Arc<CoreState>, stop: &AtomicBool) {
        while !stop.load(Ordering::SeqCst) {
            match listener.accept() {
                Ok((stream, _)) => {
                    // Installing asks RomM first, so each request has a thread.
                    if self.connections.fetch_add(1, Ordering::SeqCst) >= MAX_CONNECTIONS {
                        self.connections.fetch_sub(1, Ordering::SeqCst);
                        continue;
                    }
                    let (service, core) = (self.clone(), core.clone());
                    let spawned = std::thread::Builder::new().spawn(move || {
                        service.handle(stream, &core);
                        service.connections.fetch_sub(1, Ordering::SeqCst);
                    });
                    if spawned.is_err() {
                        self.connections.fetch_sub(1, Ordering::SeqCst);
                    }
                }
                Err(_) => std::thread::sleep(Duration::from_millis(100)),
            }
        }
    }

    fn nonce(&self) -> String {
        let nonce = random_key();
        let mut nonces = lock(&self.nonces);
        nonces.retain(|(_, at)| at.elapsed() < NONCE_LIFE);
        if nonces.len() >= MAX_NONCES {
            nonces.pop_front();
        }
        nonces.push_back((nonce.clone(), Instant::now()));
        nonce
    }

    /// Whether this machine gave the nonce out; it works once.
    fn take_nonce(&self, nonce: &str) -> bool {
        let mut nonces = lock(&self.nonces);
        nonces.retain(|(_, at)| at.elapsed() < NONCE_LIFE);
        let found = nonces.iter().position(|(held, _)| held == nonce);
        found.map(|index| nonces.remove(index)).is_some()
    }

    fn handle(&self, mut stream: TcpStream, core: &Arc<CoreState>) {
        let _ = stream.set_nonblocking(false);
        let _ = stream.set_read_timeout(Some(IO_TIMEOUT));
        let _ = stream.set_write_timeout(Some(IO_TIMEOUT));
        let Some(request) = read_request(&mut stream) else {
            return respond(&mut stream, 400, &json!({"error": "bad_request"}));
        };
        match (request.method.as_str(), request.path.as_str()) {
            ("GET", "/manage/nonce") => {
                respond(&mut stream, 200, &json!({"nonce": self.nonce()}));
            }
            ("POST", "/manage") => {
                let envelope = serde_json::from_slice(&request.body).unwrap_or(Value::Null);
                match self.open_envelope(core, &envelope) {
                    Ok((phone, secret, nonce, body)) => {
                        let (status, answer) = match self.answer(core, &phone, &body) {
                            Ok(answer) => (200, answer),
                            Err(error) => (
                                error.status,
                                json!({"error": error.error, "extra": error.extra}),
                            ),
                        };
                        let body = answer.to_string();
                        let signed = sign(&secret, &["answer", &nonce, &status.to_string(), &body]);
                        respond(
                            &mut stream,
                            200,
                            &json!({"status": status, "body": body, "sign": signed}),
                        );
                    }
                    Err(code) => respond(&mut stream, 403, &json!({"error": code})),
                }
            }
            _ => respond(&mut stream, 404, &json!({"error": "not_found"})),
        }
    }

    /// The phone, its secret, the nonce and the request, once the signature
    /// holds.
    fn open_envelope(
        &self,
        core: &CoreState,
        envelope: &Value,
    ) -> Result<(String, String, String, Value), &'static str> {
        let text = |key: &str| envelope[key].as_str().unwrap_or("").to_string();
        let (phone, nonce, body) = (text("phone"), text("nonce"), text("body"));
        let secret = load(core)
            .iter()
            .find(|entry| entry["id"] == json!(phone))
            .and_then(|entry| entry["secret"].as_str().map(str::to_string))
            .filter(|secret| !secret.is_empty())
            .ok_or("unknown_phone")?;
        if !same_key(&text("sign"), &sign(&secret, &["request", &nonce, &body])) {
            return Err("unknown_phone");
        }
        if !self.take_nonce(&nonce) {
            return Err("stale");
        }
        let body = serde_json::from_str(&body).map_err(|_| "bad_request")?;
        Ok((phone, secret, nonce, body))
    }

    /// Everything a linked phone may do here.
    fn answer(
        &self,
        core: &Arc<CoreState>,
        phone: &str,
        body: &Value,
    ) -> Result<Value, CommandError> {
        match body["action"].as_str().unwrap_or("") {
            "state" => Ok(machine_state(core)),
            "install" => {
                same_game(core, body)?;
                install_from(core, body)
            }
            "uninstall" => {
                let rom = int_of(body.get("rom_id"));
                // Named when the phone took the id from its own library.
                if let Some(name) = body["fs_name"].as_str() {
                    remote::same_rom(core, rom, name)?;
                }
                let session = core.play.session();
                if session["active"] == true && int_of(session.get("rom_id")) == rom {
                    return Err(CommandError::new(
                        409,
                        "That game is being played on this machine. Close it there first.",
                    ));
                }
                let game = core.state.install_for(rom).unwrap_or(Value::Null);
                let answer = uninstall_from(core, rom)?;
                let name = game["name"].as_str().unwrap_or("A game");
                self.notice("uninstall", &phone_name(core, phone), name);
                Ok(answer)
            }
            "call" => {
                let command = body["command"].as_str().unwrap_or("");
                remote::run(core, command, &body["args"], &body["names"])
            }
            "cancel" => downloads_cancel_payload(core, body["id"].as_str().unwrap_or("")),
            "clear" => Ok(downloads_clear_payload(core)),
            "unlink" => {
                // The answer goes out on the connection that is open already.
                let name = phone_name(core, phone);
                self.forget(core, phone)?;
                self.notice("unlink", &name, "");
                Ok(json!({"ok": true}))
            }
            _ => Err(CommandError::new(
                400,
                "This machine's RomMArcade is older than the phone's. Update it, then try again.",
            )),
        }
    }
}

fn phone_name(core: &CoreState, id: &str) -> String {
    load(core)
        .iter()
        .find(|phone| phone["id"].as_str() == Some(id))
        .and_then(|phone| phone["name"].as_str())
        .unwrap_or("Your phone")
        .to_string()
}

/// What the phone's page for this machine shows.
fn machine_state(core: &CoreState) -> Value {
    let server = core.status.config().active_server().unwrap_or(Value::Null);
    // The list the machine's own page shows leaves out games RomM no longer
    // has; without RomM, what is on the disk is still the truth.
    let installs = installs_payload(core)
        .map(|payload| payload["installs"].clone())
        .unwrap_or_else(|_| json!(core.state.installs()));
    json!({
        "name": machine_name(),
        "version": env!("ROMMARCADE_VERSION"),
        "server": server["url"],
        "installs": installs,
        "downloads": downloads_list_payload(core)["downloads"],
    })
}

/// A game is named by its id in RomM, and an id means another game on another
/// server: refuse unless the file name matches too.
fn same_game(core: &CoreState, body: &Value) -> Result<(), CommandError> {
    let expected = body["fs_name"].as_str().unwrap_or("");
    let client = active_client(core.status.config())?;
    let rom = match client.rom(int_of(body.get("rom_id"))) {
        Ok(rom) => rom,
        // Another server's library, or a game removed since the phone read it.
        Err(error) if error.status == 404 => {
            return Err(CommandError::new(
                409,
                "The RomM server this machine uses doesn't have this game. Sign the phone and the machine in to the same server.",
            ));
        }
        Err(error) => return Err(CommandError::from_romm(error)),
    };
    if expected.is_empty() || rom["fs_name"].as_str() != Some(expected) {
        return Err(CommandError::new(
            409,
            "This machine uses a different RomM server than the phone, so it can't tell which game you mean. Use the same server on both.",
        ));
    }
    Ok(())
}

// -- the search ---------------------------------------------------------------

fn serve_search(socket: &UdpSocket, id: &str, port: u16, stop: &AtomicBool) {
    let _ = socket.set_read_timeout(Some(Duration::from_millis(500)));
    let mut buffer = [0u8; 512];
    while !stop.load(Ordering::SeqCst) {
        match socket.recv_from(&mut buffer) {
            Ok((length, from)) => {
                if let Some(reply) = search_reply(&buffer[..length], id, port) {
                    let _ = socket.send_to(reply.as_bytes(), from);
                }
            }
            Err(error) if matches!(error.kind(), ErrorKind::WouldBlock | ErrorKind::TimedOut) => {}
            Err(_) => std::thread::sleep(Duration::from_millis(100)),
        }
    }
}

fn search_reply(asked: &[u8], id: &str, port: u16) -> Option<String> {
    let asked: Value = serde_json::from_slice(asked).ok()?;
    (asked["rommarcade"] == "find" && asked["id"] == json!(id))
        .then(|| json!({"rommarcade": "here", "id": id, "port": port}).to_string())
}

/// Ask the local network where the machine is now.
fn search(id: &str) -> Option<String> {
    let socket = UdpSocket::bind((Ipv4Addr::UNSPECIFIED, 0)).ok()?;
    socket.set_broadcast(true).ok()?;
    let question = json!({"rommarcade": "find", "id": id}).to_string();
    let _ = socket.send_to(question.as_bytes(), (Ipv4Addr::BROADCAST, PORT));
    // Some Wi-Fi drivers drop the address above; most home networks are a /24.
    if let Some(IpAddr::V4(own)) = default_route_address() {
        let [a, b, c, _] = own.octets();
        let _ = socket.send_to(question.as_bytes(), (Ipv4Addr::new(a, b, c, 255), PORT));
    }
    let until = Instant::now() + Duration::from_millis(1200);
    let mut buffer = [0u8; 512];
    loop {
        let left = until.saturating_duration_since(Instant::now());
        if left.is_zero() {
            return None;
        }
        socket.set_read_timeout(Some(left)).ok()?;
        let (length, from) = socket.recv_from(&mut buffer).ok()?;
        let reply: Value = serde_json::from_slice(&buffer[..length]).unwrap_or(Value::Null);
        let port = reply["port"]
            .as_u64()
            .and_then(|port| u16::try_from(port).ok());
        if let (true, Some(port)) = (
            reply["rommarcade"] == "here" && reply["id"] == json!(id),
            port,
        ) {
            return Some(SocketAddr::new(from.ip(), port).to_string());
        }
    }
}

// -- the phone's side ---------------------------------------------------------

/// A linked machine, as the phone reaches it.
pub struct Machine<'a> {
    pub id: &'a str,
    pub name: &'a str,
    pub host: &'a str,
    pub secret: &'a str,
}

fn coded(status: u16, code: &str, message: String) -> CommandError {
    let mut error = CommandError::new(status, message);
    error.extra.insert("code".into(), json!(code));
    error
}

fn offline(name: &str) -> CommandError {
    coded(
        504,
        "offline",
        format!("{name} is offline. Open RomMArcade on it, and check that this phone is on the same network."),
    )
}

/// Ask a machine for something: its answer, and the address it answered at.
pub fn ask(machine: &Machine, phone: &str, body: &Value) -> Result<(Value, String), CommandError> {
    match exchange(machine, machine.host, phone, body) {
        Err(error) if error.extra.get("code") == Some(&json!("offline")) => {
            let host = search(machine.id)
                .filter(|host| host != machine.host)
                .ok_or(error)?;
            exchange(machine, &host, phone, body).map(|answer| (answer, host))
        }
        result => result.map(|answer| (answer, machine.host.to_string())),
    }
}

fn exchange(
    machine: &Machine,
    host: &str,
    phone: &str,
    body: &Value,
) -> Result<Value, CommandError> {
    let name = machine.name;
    // Removing an emulator can take minutes; the page waits as long for its own.
    let patience = if body["action"] == "call" { 300 } else { 60 };
    let client = reqwest::blocking::Client::builder()
        .connect_timeout(Duration::from_secs(3))
        .timeout(Duration::from_secs(patience))
        // The machine is on this network, whatever proxy the phone has set.
        .no_proxy()
        .build()
        .map_err(|error| CommandError::new(500, error.to_string()))?;
    let nonce = client
        .get(format!("http://{host}/manage/nonce"))
        .timeout(Duration::from_secs(6))
        .send()
        .and_then(|answer| answer.json::<Value>())
        .ok()
        .and_then(|answer| answer["nonce"].as_str().map(str::to_string))
        .ok_or_else(|| offline(name))?;
    let body = body.to_string();
    // From here the machine may have acted, so a lost answer is not "offline":
    // that would send the request again.
    let answer: Value = client
        .post(format!("http://{host}/manage"))
        .json(&json!({
            "phone": phone,
            "nonce": nonce,
            "body": body,
            "sign": sign(machine.secret, &["request", &nonce, &body]),
        }))
        .send()
        .and_then(|answer| answer.json())
        .map_err(|_| {
            coded(
                504,
                "lost",
                format!("{name} stopped answering, so the change may not have been made. Check it, then try again."),
            )
        })?;
    if answer["error"] == "unknown_phone" {
        return Err(coded(
            403,
            "unknown_phone",
            format!("{name} no longer lets this phone manage it. On {name}, open Settings, then Phone, and scan its code again."),
        ));
    }
    let status = answer["status"].as_u64().unwrap_or(0) as u16;
    let text = answer["body"].as_str().unwrap_or("");
    let expected = sign(
        machine.secret,
        &["answer", &nonce, &status.to_string(), text],
    );
    if !same_key(answer["sign"].as_str().unwrap_or(""), &expected) {
        // Another device has the machine's old address.
        return Err(offline(name));
    }
    let answer: Value = serde_json::from_str(text).unwrap_or(Value::Null);
    if status == 200 {
        return Ok(answer);
    }
    let message = answer["error"]
        .as_str()
        .unwrap_or("The machine refused the request.");
    let mut error = CommandError::new(status, message);
    if let Some(extra) = answer["extra"].as_object() {
        error.extra.extend(extra.clone());
    }
    Err(error)
}

// -- commands ------------------------------------------------------------------

#[tauri::command]
pub fn core_phones(
    core: tauri::State<'_, Arc<CoreState>>,
    link: tauri::State<'_, Arc<crate::link::LinkService>>,
) -> Value {
    link.phones.list(&core)
}

#[tauri::command]
pub fn core_phone_forget(
    core: tauri::State<'_, Arc<CoreState>>,
    link: tauri::State<'_, Arc<crate::link::LinkService>>,
    id: String,
) -> Result<Value, CommandError> {
    link.phones.forget(&core, &id)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::commands::core::tests::{core_for, stub_log};

    const SECRET: &str = "00112233445566778899aabbccddeeff";

    fn machine(romm: &str) -> (Arc<CoreState>, Arc<PhoneService>, String) {
        let dir = std::env::temp_dir().join(format!("rommarcade-phones-{}", random_key()));
        std::fs::create_dir_all(&dir).unwrap();
        let core = Arc::new(core_for(&dir, romm));
        let service = Arc::new(PhoneService::default());
        service.add(&core, "phone-1", "Pixel", SECRET).unwrap();
        let port = service.start(&core).unwrap();
        (core, service, format!("127.0.0.1:{port}"))
    }

    fn send(host: &str, secret: &str, body: Value) -> Result<Value, CommandError> {
        let machine = Machine {
            id: "nobody-answers-to-this",
            name: "Cabinet",
            host,
            secret,
        };
        exchange(&machine, host, "phone-1", &body)
    }

    fn code(error: &CommandError) -> &str {
        error.extra["code"].as_str().unwrap()
    }

    #[test]
    fn a_linked_phone_sees_the_machine() {
        let (_core, _service, host) = machine("http://127.0.0.1:9");
        let state = send(&host, SECRET, json!({"action": "state"})).unwrap();
        assert_eq!(state["server"], json!("http://127.0.0.1:9"));
        assert_eq!(state["installs"], json!([]));
        assert_eq!(state["downloads"], json!([]));
    }

    #[test]
    fn a_wrong_secret_or_an_unlinked_phone_is_refused() {
        let (core, service, host) = machine("http://127.0.0.1:9");
        let wrong = send(&host, &"f".repeat(32), json!({"action": "state"})).unwrap_err();
        assert_eq!(code(&wrong), "unknown_phone");
        // Another phone keeps the port open, so the refusal is the answer.
        service.add(&core, "phone-2", "Tablet", "other").unwrap();
        service.forget(&core, "phone-1").unwrap();
        let gone = send(&host, SECRET, json!({"action": "state"})).unwrap_err();
        assert_eq!(code(&gone), "unknown_phone");
    }

    #[test]
    fn a_request_works_once_and_only_as_it_was_signed() {
        let (core, service, _host) = machine("http://127.0.0.1:9");
        let nonce = service.nonce();
        let body = json!({"action": "state"}).to_string();
        let mut envelope = json!({
            "phone": "phone-1", "nonce": nonce, "body": body,
            "sign": sign(SECRET, &["request", &nonce, &body]),
        });
        assert!(service.open_envelope(&core, &envelope).is_ok());
        assert_eq!(
            service.open_envelope(&core, &envelope).unwrap_err(),
            "stale"
        );
        envelope["body"] = json!(json!({"action": "clear"}).to_string());
        let changed = service.open_envelope(&core, &envelope).unwrap_err();
        assert_eq!(changed, "unknown_phone");
    }

    #[test]
    fn a_nonce_this_machine_never_gave_out_is_refused() {
        let (core, service, _host) = machine("http://127.0.0.1:9");
        let body = json!({"action": "state"}).to_string();
        let envelope = json!({
            "phone": "phone-1", "nonce": "made-up", "body": body,
            "sign": sign(SECRET, &["request", "made-up", &body]),
        });
        assert_eq!(
            service.open_envelope(&core, &envelope).unwrap_err(),
            "stale"
        );
    }

    #[test]
    fn an_answer_nobody_signed_is_not_the_machine() {
        let (host, _) = stub_log(vec![
            (200, json!({"nonce": "n"})),
            (200, json!({"status": 200, "body": "{}", "sign": "00"})),
        ]);
        let host = host.trim_start_matches("http://").to_string();
        let error = send(&host, SECRET, json!({"action": "state"})).unwrap_err();
        assert_eq!(code(&error), "offline");
    }

    #[test]
    fn a_closed_machine_is_offline() {
        let error = send("127.0.0.1:9", SECRET, json!({"action": "state"})).unwrap_err();
        assert_eq!(code(&error), "offline");
        assert!(error.error.contains("Cabinet is offline"));
    }

    #[test]
    fn a_game_from_another_server_is_not_installed() {
        let (romm, _) = stub_log(vec![(200, json!({"id": 7, "fs_name": "Zelda.nes"}))]);
        let (core, _service, host) = machine(&romm);
        let ask = json!({"action": "install", "rom_id": 7, "fs_name": "Mario.nes"});
        let error = send(&host, SECRET, ask).unwrap_err();
        assert_eq!(error.status, 409);
        assert!(
            error.error.contains("different RomM server"),
            "{}",
            error.error
        );
        assert!(core.downloads.list().is_empty());
    }

    #[test]
    fn a_game_the_machines_server_lacks_names_the_servers() {
        let (romm, _) = stub_log(vec![(404, json!({"detail": "Rom not found"}))]);
        let (core, _service, host) = machine(&romm);
        let ask = json!({"action": "install", "rom_id": 7, "fs_name": "Mario.nes"});
        let error = send(&host, SECRET, ask).unwrap_err();
        assert_eq!(error.status, 409);
        assert!(error.error.contains("same server"), "{}", error.error);
        assert!(core.downloads.list().is_empty());
    }

    #[test]
    fn refusals_and_unknown_actions_reach_the_phone() {
        let (_core, _service, host) = machine("http://127.0.0.1:9");
        let missing = send(&host, SECRET, json!({"action": "uninstall", "rom_id": 5}));
        assert_eq!(missing.unwrap_err().status, 404);
        let unknown = send(&host, SECRET, json!({"action": "reformat"}));
        assert_eq!(unknown.unwrap_err().status, 400);
    }

    #[test]
    fn a_game_a_phone_uninstalls_is_announced_here_once() {
        let platform = json!([{"id": 1, "slug": "nes", "fs_slug": "nes", "name": "NES"}]);
        let (romm, _) = stub_log(vec![(200, platform.clone()), (200, platform)]);
        let (core, service, host) = machine(&romm);
        let rom =
            json!({"id": 7, "name": "Zelda", "platform_fs_slug": "nes", "platform_slug": "nes"});
        let folder = crate::commands::installs::platform_of(&core, &["nes".into(), String::new()])
            .unwrap()
            .unwrap()["local"]["path"]
            .as_str()
            .map(PathBuf::from)
            .unwrap();
        std::fs::create_dir_all(&folder).unwrap();
        let file = folder.join(format!("{}.nes", random_key()));
        std::fs::write(&file, "x").unwrap();
        core.state
            .record_install(&rom, file.to_str().unwrap(), 1, "nes");
        send(&host, SECRET, json!({"action": "uninstall", "rom_id": 7})).unwrap();
        assert!(!file.exists());
        assert_eq!(
            service.take_notices(),
            vec![json!({"action": "uninstall", "phone": "Pixel", "game": "Zelda"})]
        );
        assert!(service.take_notices().is_empty());
        // One that is refused is not announced.
        send(&host, SECRET, json!({"action": "uninstall", "rom_id": 7})).unwrap_err();
        assert!(service.take_notices().is_empty());
    }

    fn call(command: &str, args: Value, names: Value) -> Value {
        json!({"action": "call", "command": command, "args": args, "names": names})
    }

    fn with_zelda() -> (Arc<CoreState>, Arc<PhoneService>, String) {
        let made = machine("http://127.0.0.1:9");
        let server = crate::commands::core::active_server_id(made.0.status.config());
        let library = vec![json!({"id": 7, "name": "Zelda", "fs_name": "Zelda.nes"})];
        made.0.shelf.put(&server, library);
        made
    }

    #[test]
    fn a_phone_plays_a_game_only_when_both_mean_the_same_one() {
        let (core, _service, host) = with_zelda();
        let ask = |name: &str| {
            let args = json!({"body": {"rom_id": 7}});
            send(
                &host,
                SECRET,
                call("core_play", args, json!({"fs_name": name})),
            )
            .unwrap_err()
        };
        for other in ["Mario.nes", ""] {
            let error = ask(other);
            assert_eq!(error.status, 409);
            assert!(error.error.contains("different RomM server"), "{error:?}");
        }
        // The same game gets past the check, to what playing it needs.
        assert!(!ask("Zelda.nes").error.contains("different RomM server"));
        let names = remote::names(&core, &json!({"body": {"rom_id": 7}})).unwrap();
        assert_eq!(names, json!({"fs_name": "Zelda.nes"}));
    }

    #[test]
    fn a_picked_machine_is_asked_by_the_names_the_phone_knows() {
        let (core, service, host) = with_zelda();
        let phone = |fs_name: &str| {
            let (core, _, _) = machine("http://127.0.0.1:9");
            let server = crate::commands::core::active_server_id(core.status.config());
            let library = vec![json!({"id": 7, "fs_name": fs_name})];
            core.shelf.put(&server, library);
            core
        };
        let ask = |core: &Arc<CoreState>, request: Value| {
            let den = json!({"id": "den", "name": "Den", "manage_host": host, "secret": SECRET});
            let path = store_path(core).with_file_name("arcades.json");
            let list = json!({"arcades": [den], "selected": "den"}).to_string();
            std::fs::write(path, list).unwrap();
            let body = json!({"id": "den", "named": true, "request": request});
            crate::arcades::manage_payload(core, &body)
        };
        let playtime =
            json!({"action": "call", "command": "core_rom_playtime", "args": {"rom": 7}});
        let uninstall = json!({"action": "uninstall", "rom_id": 7});
        let same = phone("Zelda.nes");
        // The machine knows a phone by its device identifier.
        service
            .add(&core, &same.device_identifier, "Pixel", SECRET)
            .unwrap();
        assert_eq!(
            ask(&same, playtime.clone()).unwrap()["playtime"]["rom_id"],
            json!(7)
        );
        assert_eq!(ask(&same, uninstall.clone()).unwrap_err().status, 404);
        let other = phone("Mario.nes");
        service
            .add(&core, &other.device_identifier, "Tablet", SECRET)
            .unwrap();
        assert_eq!(ask(&other, playtime).unwrap_err().status, 409);
        assert_eq!(ask(&other, uninstall).unwrap_err().status, 409);
    }

    #[test]
    fn a_named_uninstall_checks_the_game_too() {
        let (_core, _service, host) = with_zelda();
        let ask = |name: &str| {
            let body = json!({"action": "uninstall", "rom_id": 7, "fs_name": name});
            send(&host, SECRET, body).unwrap_err().status
        };
        assert_eq!((ask("Mario.nes"), ask("Zelda.nes")), (409, 404));
    }

    #[test]
    fn a_phone_reads_this_machines_play_time_and_emulators() {
        let (_core, _service, host) = with_zelda();
        let names = json!({"fs_name": "Zelda.nes"});
        let answer = send(
            &host,
            SECRET,
            call("core_rom_playtime", json!({"rom": 7}), names),
        );
        assert_eq!(answer.unwrap()["playtime"]["rom_id"], json!(7));
        let answer = send(
            &host,
            SECRET,
            call(
                "core_emulation_platform",
                json!({"platform": "psx"}),
                json!({}),
            ),
        );
        assert!(answer.unwrap()["emulators"].is_array());
    }

    #[test]
    fn settings_and_passwords_are_not_for_a_phone() {
        let (_core, _service, host) = machine("http://127.0.0.1:9");
        let password = json!({"body": {"username": "me", "password": "secret"}});
        for (command, args) in [
            ("core_config_save", json!({"body": {}})),
            ("core_lock_disable", json!({"body": {}})),
            ("core_emulation_cheevos_login", password),
        ] {
            let error = send(&host, SECRET, call(command, args, json!({}))).unwrap_err();
            assert_eq!(error.status, 400, "{command}");
        }
    }

    #[test]
    fn unlinking_the_last_phone_closes_the_port() {
        let (_core, service, host) = machine("http://127.0.0.1:9");
        send(&host, SECRET, json!({"action": "unlink"})).unwrap();
        assert_eq!(service.take_notices()[0]["action"], json!("unlink"));
        std::thread::sleep(Duration::from_millis(500));
        assert!(TcpStream::connect(&host).is_err());
    }

    #[test]
    fn the_list_and_the_file_keep_the_secret() {
        let (core, service, _host) = machine("http://127.0.0.1:9");
        let list = service.list(&core).to_string();
        assert!(list.contains("Pixel") && !list.contains(SECRET));
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mode = std::fs::metadata(store_path(&core)).unwrap().permissions();
            assert_eq!(mode.mode() & 0o777, 0o600);
        }
    }

    #[test]
    fn only_the_machine_asked_for_answers_a_search() {
        let ask = |id: &str| json!({"rommarcade": "find", "id": id}).to_string();
        let reply = search_reply(ask("me").as_bytes(), "me", 4000).unwrap();
        assert!(reply.contains("4000"));
        assert!(search_reply(ask("you").as_bytes(), "me", 4000).is_none());
        assert!(search_reply(b"noise", "me", 4000).is_none());
    }
}
