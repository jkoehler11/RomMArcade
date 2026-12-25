//! Games sent here from RomM's own page ("Install on device").
//!
//! RomM keeps a request until the device it names takes it, so this asks
//! while the app runs, puts each game in the download queue and tells RomM how
//! it ended.  Only a sign-in that belongs to a device may take requests: one
//! made by pairing, not a password or a token made by hand.

use std::sync::{Arc, Mutex, MutexGuard, PoisonError};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use serde_json::{json, Value};

use super::core::{
    active_client, emulation_core, fetch_detail_rom, int_of, or_empty, CommandError, CoreState,
};
use super::emulation::away;
use super::installs::install_rom;
use crate::domain::config::truthy;
use crate::domain::romm::{RomMClient, RomMError};
use crate::domain::saves::parse_iso;

/// RomM shows a device as online for 90 seconds after it asked.
const EVERY: Duration = Duration::from_secs(30);
/// While a game sent here downloads, so canceling it in RomM stops it soon.
const MOVING: Duration = Duration::from_secs(10);
/// For what only a new sign-in or RomM's own settings change.
const SELDOM: Duration = Duration::from_secs(600);
/// How often a running download is looked at, and the settings otherwise.
const BUSY: Duration = Duration::from_secs(2);
const IDLE: Duration = Duration::from_secs(5);
/// RomM forgets a request after a day at the earliest.  One that is gone
/// before that was canceled there.
const KEPT: f64 = 20.0 * 3600.0;
/// The longest reason RomM takes.
const REASON: usize = 500;

/// Whether games can be sent here, as Settings says it.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
enum State {
    /// Not asked yet, or there is no server to ask.
    #[default]
    Unknown,
    Off,
    On,
    /// This sign-in is not a device's.
    Pair,
    /// RomM is too old for it.
    Old,
    /// It is turned off on the server.
    Disabled,
    Offline,
    /// Android has not allowed this app to write games yet.
    Storage,
}

impl State {
    fn name(self) -> &'static str {
        match self {
            State::Unknown => "unknown",
            State::Off => "off",
            State::On => "on",
            State::Pair => "pair",
            State::Old => "old",
            State::Disabled => "disabled",
            State::Offline => "offline",
            State::Storage => "storage",
        }
    }

    fn next(self) -> Duration {
        match self {
            State::Unknown | State::On | State::Offline | State::Storage => EVERY,
            State::Off | State::Pair | State::Old | State::Disabled => SELDOM,
        }
    }
}

/// A request this machine took.
struct Sent {
    id: String,
    rom_id: i64,
    device: String,
    /// Who it was sent to: the player may change before it is done.
    sign_in: String,
    client: RomMClient,
    job: String,
    /// When RomM last touched it, in seconds since 1970.
    taken: f64,
    /// RomM's word for how it ended, and why.
    ended: Option<(&'static str, String)>,
    /// RomM did not take the report; when to try again.
    again: Option<Instant>,
}

#[derive(Default)]
struct Inbox {
    /// What the last look was about: a change is looked at right away.
    sign_in: String,
    wanted: bool,
    due: Option<Instant>,
    state: State,
    /// This machine as RomM lists it.
    device: Value,
    sent: Vec<Sent>,
}

#[derive(Default)]
pub struct RequestState {
    inbox: Mutex<Inbox>,
    /// What came in, for the window to say once.
    notices: Mutex<Vec<Value>>,
}

fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

/// RomM did not answer, or not with an answer about the request.
fn unanswered(status: u16) -> bool {
    status == 0 || status >= 500
}

fn accepts(config: &Value) -> bool {
    config.pointer("/downloads/from_romm").is_none_or(truthy)
}

/// A phone downloads into shared storage, which needs All files access.
fn may_write() -> bool {
    #[cfg(target_os = "android")]
    return crate::android::storage_granted();
    #[cfg(not(target_os = "android"))]
    true
}

/// How a game is put in the download queue: the job, or the game's name and
/// why there is none.
type Start<'a> = &'a dyn Fn(&CoreState, &RomMClient, i64) -> Result<Value, (String, CommandError)>;

fn start(
    core: &CoreState,
    client: &RomMClient,
    rom_id: i64,
) -> Result<Value, (String, CommandError)> {
    let mut name = String::new();
    let started = emulation_core(&core.native, core.status.config())
        .and_then(|_| fetch_detail_rom(core, client, rom_id))
        .and_then(|rom| {
            let mut names = ["name", "fs_name"]
                .map(|key| or_empty(rom.get(key)))
                .into_iter();
            name = names.find(|name| !name.is_empty()).unwrap_or_default();
            install_rom(core, client.clone(), &rom)
        });
    match started {
        Ok(mut answer) => Ok(answer["download"].take()),
        Err(error) => Err((name, error)),
    }
}

fn takes_installs(device: &Value) -> bool {
    device["capabilities"]["remote_install"] == true
}

/// This machine among RomM's devices, or why nothing can be sent to it.
fn find(core: &CoreState, client: &RomMClient) -> Result<Value, State> {
    let beat = client.heartbeat().map_err(|_| State::Offline)?;
    match beat.pointer("/DEVICE_INSTALL/ENABLED") {
        None => return Err(State::Old),
        Some(enabled) if !truthy(enabled) => return Err(State::Disabled),
        Some(_) => {}
    }
    let rows = client.devices().map_err(|error| {
        if unanswered(error.status) {
            State::Offline
        } else {
            State::Pair
        }
    })?;
    let ours = |row: &Value| row["client_device_identifier"] == core.device_identifier.as_str();
    rows.into_iter().find(ours).ok_or(State::Pair)
}

/// Tell RomM whether to offer this machine.
fn offer(client: &RomMClient, device: &mut Value, offered: bool) -> Result<(), RomMError> {
    if takes_installs(device) == offered {
        return Ok(());
    }
    // RomM replaces what it had, so the other flags go along.
    let mut capabilities = match device["capabilities"].take() {
        Value::Object(flags) => Value::Object(flags),
        _ => json!({}),
    };
    let had = capabilities.clone();
    capabilities["remote_install"] = json!(offered);
    let id = or_empty(device.get("id"));
    let told = client.change_device(&id, &json!({"capabilities": capabilities}));
    device["capabilities"] = if told.is_ok() { capabilities } else { had };
    told.map(|_| ())
}

/// How a request ended here, once it has.
fn outcome(core: &CoreState, sent: &Sent) -> Option<(&'static str, String)> {
    let row = core.downloads.row(&sent.job);
    let canceled = || ("failed", "The download was canceled there.".to_string());
    match row["status"].as_str() {
        Some("done") => Some(("done", String::new())),
        Some("error") => Some(("failed", or_empty(row.get("error")))),
        Some("canceled") => Some(canceled()),
        Some(_) => None,
        // Cleared from the list before this looked.
        None if core.state.install_for(sent.rom_id).is_some() => Some(("done", String::new())),
        None => Some(canceled()),
    }
}

impl RequestState {
    /// What came in since the window last asked.
    pub fn take_notices(&self) -> Vec<Value> {
        std::mem::take(&mut *lock(&self.notices))
    }

    fn notice(&self, action: &str, game: &str, reason: &str) {
        let mut notices = lock(&self.notices);
        // A hidden window does not ask: keep only the latest few for it.
        if notices.len() >= 5 {
            notices.remove(0);
        }
        notices.push(json!({"action": action, "game": game, "reason": reason}));
    }

    /// Report what has ended, and look for new requests when it is time to.
    /// Answers whether something sent here is still on its way.
    pub fn turn(&self, core: &CoreState, now: bool) -> bool {
        self.turn_with(core, now, &start)
    }

    fn turn_with(&self, core: &CoreState, now: bool, start: Start) -> bool {
        let mut inbox = lock(&self.inbox);
        report(core, &mut inbox.sent);
        let config = core.status.config();
        let wanted = accepts(&config.get());
        let client = Some(config)
            .filter(|config| !config.needs_setup())
            .and_then(|config| active_client(config).ok());
        let Some(client) = client else {
            inbox.sign_in.clear();
            inbox.device = Value::Null;
            inbox.state = State::Unknown;
            return !inbox.sent.is_empty();
        };
        let sign_in = json!([client.base_url, client.auth]).to_string();
        if inbox.sign_in != sign_in {
            inbox.device = Value::Null;
        }
        let same = inbox.sign_in == sign_in && inbox.wanted == wanted;
        if now || !same || inbox.due.is_none_or(|due| Instant::now() >= due) {
            inbox.sign_in = sign_in;
            inbox.wanted = wanted;
            let state = self.look(core, &mut inbox, &client, start);
            if state != inbox.state {
                let line = format!("games sent from RomM: {}", state.name());
                core.downloads.log(&line);
            }
            inbox.state = state;
            let moving = state == State::On && inbox.sent.iter().any(|sent| sent.ended.is_none());
            inbox.due = Some(Instant::now() + if moving { MOVING } else { state.next() });
        }
        !inbox.sent.is_empty()
    }

    fn look(
        &self,
        core: &CoreState,
        inbox: &mut Inbox,
        client: &RomMClient,
        start: Start,
    ) -> State {
        if inbox.device.is_null() {
            match find(core, client) {
                Ok(device) => inbox.device = device,
                Err(state) => return state,
            }
        }
        let mut state = match inbox.wanted {
            true if may_write() => State::On,
            true => State::Storage,
            false => State::Off,
        };
        if state == State::On {
            let id = or_empty(inbox.device.get("id"));
            match client.claim_installs(&id) {
                Ok(rows) => self.take(core, inbox, client, &rows, start),
                // The device was removed, or the server stopped doing this.
                Err(error) if error.status == 404 => {
                    inbox.device = Value::Null;
                    return State::Unknown;
                }
                // RomM knows the device, but not from this sign-in.
                Err(error) if error.auth_failed() => state = State::Pair,
                Err(_) => return State::Offline,
            }
        }
        match offer(client, &mut inbox.device, state == State::On) {
            Err(error) if error.auth_failed() => State::Pair,
            Err(_) => State::Offline,
            Ok(()) => state,
        }
    }

    /// Everything RomM says this machine holds: start what is new, and stop
    /// what is no longer there.
    fn take(
        &self,
        core: &CoreState,
        inbox: &mut Inbox,
        client: &RomMClient,
        rows: &[Value],
        start: Start,
    ) {
        let now = SystemTime::now().duration_since(UNIX_EPOCH);
        let now = now.map_or(0.0, |since| since.as_secs_f64());
        let sign_in = inbox.sign_in.clone();
        let device = or_empty(inbox.device.get("id"));
        inbox.sent.retain(|sent| {
            let held = rows.iter().any(|row| row["id"] == sent.id.as_str());
            if held || sent.sign_in != sign_in || sent.ended.is_some() {
                return true;
            }
            // Somebody here may have asked for the same game.
            let ours = core.downloads.row(&sent.job)["sent"] == sent.id.as_str();
            if ours && now - sent.taken < KEPT {
                core.downloads.cancel(&sent.job);
            }
            false
        });
        for row in rows {
            let (id, rom_id) = (or_empty(row.get("id")), int_of(row.get("rom_id")));
            if id.is_empty() || inbox.sent.iter().any(|sent| sent.id == id) {
                continue;
            }
            let (job, ended) = match start(core, client, rom_id) {
                Ok(job) if job["already"] == true => {
                    (String::new(), Some(("already_installed", String::new())))
                }
                Ok(job) => {
                    let name = or_empty(job.get("id"));
                    if job["shared"] != true {
                        core.downloads.mark_sent(&name, &id);
                        self.notice("install", &or_empty(job.get("name")), "");
                    }
                    (name, None)
                }
                Err((name, error)) => {
                    let why = &error.error;
                    let line = format!("rom {rom_id}, sent from RomM, did not start: {why}");
                    core.downloads.log(&line);
                    // RomM stopped answering: the next look tries again.
                    if error.romm_status.is_some_and(unanswered) {
                        continue;
                    }
                    self.notice("refused", &name, why);
                    (String::new(), Some(("failed", error.error)))
                }
            };
            inbox.sent.push(Sent {
                id,
                rom_id,
                device: device.clone(),
                sign_in: sign_in.clone(),
                client: client.clone(),
                job,
                taken: parse_iso(&or_empty(row.get("updated_at"))).unwrap_or(now),
                ended,
                again: None,
            });
        }
        report(core, &mut inbox.sent);
    }

    fn answer(&self, core: &CoreState) -> Value {
        let inbox = lock(&self.inbox);
        json!({
            "enabled": accepts(&core.status.config().get()),
            "state": inbox.state.name(),
            "device": inbox.device["name"],
        })
    }
}

/// Tell RomM how each one ended.  What it does not answer to is kept.
fn report(core: &CoreState, sent: &mut Vec<Sent>) {
    sent.retain_mut(|sent| {
        if sent.ended.is_none() {
            sent.ended = outcome(core, sent);
        }
        let Some((status, reason)) = &sent.ended else {
            return true;
        };
        if sent.again.is_some_and(|again| Instant::now() < again) {
            return true;
        }
        let mut body = json!({"status": status});
        if !reason.is_empty() {
            body["reason"] = json!(reason.chars().take(REASON).collect::<String>());
        }
        let told = sent.client.report_install(&sent.device, &sent.id, &body);
        let later = told.is_err_and(|error| unanswered(error.status));
        sent.again = Some(Instant::now() + EVERY);
        later
    });
}

/// Look for requests for as long as the app runs.
pub fn watch(core: &Arc<CoreState>) {
    let core = core.clone();
    let spawned = std::thread::Builder::new()
        .name("requests".to_string())
        .spawn(move || loop {
            let busy = core.requests.turn(&core, false);
            std::thread::sleep(if busy { BUSY } else { IDLE });
        });
    if let Err(error) = spawned {
        println!("rommarcade: games sent from RomM are not looked for: {error}");
    }
}

/// `GET /api/requests`: whether games can be sent here, asked now.
#[tauri::command]
pub async fn core_requests(core: tauri::State<'_, Arc<CoreState>>) -> Result<Value, CommandError> {
    away(core, |core| {
        core.requests.turn(core, true);
        Ok(core.requests.answer(core))
    })
    .await
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::commands::core::tests::{core_for, temp_dir};
    use std::io::{Read, Write};
    use std::net::{TcpListener, TcpStream};
    use std::path::PathBuf;

    /// RomM as far as this module asks it.
    struct Romm {
        beat: Value,
        /// Whether the sign-in belongs to the device.
        bound: bool,
        device: Value,
        requests: Vec<Value>,
        /// What the device reported.
        reports: Vec<Value>,
        claims: usize,
        /// The game's bytes wait while this is on.
        slow: bool,
        /// Reports are answered with a server error.
        broken: bool,
    }

    impl Romm {
        fn answer(&mut self, method: &str, path: &str, body: Value) -> (u16, String) {
            let gone = || (404, json!({"detail": "not found"}).to_string());
            let said = |value: &Value| (200, value.to_string());
            match (method, path) {
                ("GET", "/api/heartbeat") => said(&self.beat),
                ("GET", "/api/devices") => said(&json!([
                    {"id": "tablet", "client_device_identifier": "somebody", "capabilities": null},
                    self.device
                ])),
                ("PUT", "/api/devices/dev-1") => {
                    self.device["capabilities"] = body["capabilities"].clone();
                    said(&self.device)
                }
                ("POST", "/api/devices/dev-1/installs/claim") if !self.bound => {
                    (403, json!({"detail": "Only the device itself"}).to_string())
                }
                ("POST", "/api/devices/dev-1/installs/claim") => {
                    self.claims += 1;
                    said(&json!(self.requests))
                }
                ("PUT", _) if self.broken => (503, String::new()),
                ("PUT", _) => {
                    let id = path.strip_prefix("/api/devices/dev-1/installs/");
                    let at = self
                        .requests
                        .iter()
                        .position(|row| row["id"].as_str() == id);
                    let Some(at) = at else { return gone() };
                    let mut row = self.requests.remove(at);
                    row["status"] = body["status"].clone();
                    row["reason"] = body["reason"].clone();
                    self.reports.push(row.clone());
                    said(&row)
                }
                _ => gone(),
            }
        }
    }

    fn handle(mut stream: TcpStream, romm: &Mutex<Romm>) {
        let mut head = Vec::new();
        let mut byte = [0u8; 1];
        while !head.ends_with(b"\r\n\r\n") {
            if stream.read(&mut byte).unwrap_or(0) == 0 {
                return;
            }
            head.push(byte[0]);
        }
        let head = String::from_utf8_lossy(&head).to_lowercase();
        let length = head
            .lines()
            .find_map(|line| line.strip_prefix("content-length:"));
        let mut body = vec![0u8; length.map_or(0, |length| length.trim().parse().unwrap())];
        stream.read_exact(&mut body).unwrap();
        let mut first = head.split(' ');
        let method = first.next().unwrap().to_uppercase();
        let path = first.next().unwrap().to_string();
        let (status, text) = if path.starts_with("/api/roms/") {
            while lock(romm).slow {
                std::thread::sleep(Duration::from_millis(5));
            }
            (200, "GAME".to_string())
        } else {
            let body = serde_json::from_slice(&body).unwrap_or(Value::Null);
            lock(romm).answer(&method, &path, body)
        };
        let _ = write!(
            stream,
            "HTTP/1.1 {status} X\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{text}",
            text.len()
        );
    }

    /// A paired machine, what RomM has for it, and where its games go.
    fn paired(name: &str) -> (CoreState, Arc<Mutex<Romm>>, PathBuf) {
        let romm = Arc::new(Mutex::new(Romm {
            beat: json!({"DEVICE_INSTALL": {"ENABLED": true}}),
            bound: true,
            device: json!({
                "id": "dev-1", "name": "Cabinet", "client_device_identifier": "rommarcade-test",
                "capabilities": {"other": true},
            }),
            requests: Vec::new(),
            reports: Vec::new(),
            claims: 0,
            slow: false,
            broken: false,
        }));
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("http://{}", listener.local_addr().unwrap());
        let served = romm.clone();
        std::thread::spawn(move || {
            for stream in listener.incoming().flatten() {
                let romm = served.clone();
                std::thread::spawn(move || handle(stream, &romm));
            }
        });
        let dir = temp_dir(name);
        (core_for(&dir, &url), romm, dir.join("games"))
    }

    fn request(id: &str, rom_id: i64) -> Value {
        let now = crate::domain::config::now_utc_iso();
        json!({"id": id, "rom_id": rom_id, "status": "taken", "updated_at": now})
    }

    fn zelda(core: &CoreState, client: &RomMClient, games: &PathBuf) -> Value {
        let rom = json!({
            "id": 7, "name": "Zelda", "fs_name": "Zelda.nes", "fs_size_bytes": 4,
            "files": [{"id": 1, "file_name": "Zelda.nes", "is_top_level": true, "file_size_bytes": 4}],
        });
        let mapping = json!({"platform": "nes", "path": games});
        core.downloads
            .add_rom(&rom, &mapping, client.clone())
            .unwrap()
    }

    /// Turns until what was sent has been dealt with.
    fn finish(core: &CoreState, start: Start) {
        let began = Instant::now();
        while core.requests.turn_with(core, false, start) {
            assert!(began.elapsed() < Duration::from_secs(20), "it never ended");
            std::thread::sleep(Duration::from_millis(10));
        }
    }

    fn unused(_: &CoreState, _: &RomMClient, _: i64) -> Result<Value, (String, CommandError)> {
        panic!("nothing was sent")
    }

    #[test]
    fn a_game_sent_from_romm_is_installed_and_reported_once() {
        let (core, romm, games) = paired("sent");
        lock(&romm).requests.push(request("r1", 7));
        let asked = Mutex::new(0);
        let start: Start = &|core, client, rom_id| {
            assert_eq!(rom_id, 7);
            *lock(&asked) += 1;
            Ok(zelda(core, client, &games))
        };
        lock(&romm).slow = true;
        assert!(core.requests.turn_with(&core, false, start));
        // RomM lists it again until it is reported; it is one download.
        assert!(core.requests.turn_with(&core, true, start));
        assert_eq!((*lock(&asked), core.downloads.list().len()), (1, 1));
        assert!(lock(&romm).reports.is_empty(), "not before it is here");
        lock(&romm).slow = false;
        finish(&core, start);
        assert_eq!(std::fs::read(games.join("Zelda.nes")).unwrap(), b"GAME");
        let romm = lock(&romm);
        assert_eq!(romm.reports.len(), 1);
        assert_eq!(romm.reports[0]["status"], "done");
        let offered = json!({"other": true, "remote_install": true});
        assert_eq!(romm.device["capabilities"], offered);
        let notices = core.requests.take_notices();
        assert_eq!(
            notices,
            [json!({"action": "install", "game": "Zelda", "reason": ""})]
        );
        let answer = core.requests.answer(&core);
        assert_eq!(
            answer,
            json!({"enabled": true, "state": "on", "device": "Cabinet"})
        );
    }

    #[test]
    fn a_game_that_is_here_or_cannot_be_is_reported_as_that() {
        let (core, romm, games) = paired("answered");
        lock(&romm)
            .requests
            .extend([request("r1", 7), request("r2", 8), request("r3", 9)]);
        let client = active_client(core.status.config()).unwrap();
        let id = or_empty(zelda(&core, &client, &games).get("id"));
        while core.downloads.row(&id)["status"] != "done" {
            std::thread::sleep(Duration::from_millis(5));
        }
        let tries = Mutex::new(0);
        let start: Start = &|core, client, rom_id| match rom_id {
            7 => Ok(zelda(core, client, &games)),
            8 => Err((
                "Halo".into(),
                CommandError::new(409, "No game folder is set for Xbox."),
            )),
            _ => {
                *lock(&tries) += 1;
                let mut offline = CommandError::new(502, "No RomM server answered.");
                offline.romm_status = Some(0);
                Err((String::new(), offline))
            }
        };
        core.requests.turn_with(&core, false, start);
        core.requests.turn_with(&core, true, start);
        let romm = lock(&romm);
        let said = |at: usize| {
            (
                romm.reports[at]["status"].clone(),
                romm.reports[at]["reason"].clone(),
            )
        };
        assert_eq!(said(0), (json!("already_installed"), Value::Null));
        assert_eq!(
            said(1),
            (json!("failed"), json!("No game folder is set for Xbox."))
        );
        // The one RomM went quiet on is still there, to be tried again.
        assert_eq!(
            (romm.reports.len(), romm.requests.len(), *lock(&tries)),
            (2, 1, 2)
        );
        let notices = core.requests.take_notices();
        assert_eq!(notices.len(), 1);
        assert_eq!(
            (&notices[0]["action"], &notices[0]["game"]),
            (&json!("refused"), &json!("Halo"))
        );
    }

    #[test]
    fn canceling_works_from_both_ends_and_leaves_other_downloads_alone() {
        let (core, romm, games) = paired("canceled");
        let start: Start = &|core, client, _| Ok(zelda(core, client, &games));
        let status = |core: &CoreState| core.downloads.list()[0]["status"].clone();
        lock(&romm).slow = true;
        // Here: RomM hears of it.
        lock(&romm).requests.push(request("r1", 7));
        core.requests.turn_with(&core, false, start);
        let job = or_empty(core.downloads.list()[0].get("id"));
        core.downloads.cancel(&job);
        assert!(!core.requests.turn_with(&core, false, start));
        assert_eq!(lock(&romm).reports[0]["status"], "failed");
        // In RomM: the download stops, and there is nobody left to tell.
        let due = || lock(&core.requests.inbox).due.unwrap() - Instant::now();
        core.requests.turn_with(&core, true, start);
        assert!(due() > MOVING);
        lock(&romm).requests.push(request("r2", 7));
        core.requests.turn_with(&core, true, start);
        assert!(due() <= MOVING);
        assert_ne!(status(&core), "canceled");
        lock(&romm).requests.clear();
        assert!(!core.requests.turn_with(&core, true, start));
        assert_eq!(status(&core), "canceled");
        // Somebody here asked for the game first: theirs goes on.
        let client = active_client(core.status.config()).unwrap();
        zelda(&core, &client, &games);
        lock(&romm).requests.push(request("r3", 7));
        core.requests.turn_with(&core, true, start);
        lock(&romm).requests.clear();
        assert!(!core.requests.turn_with(&core, true, start));
        assert_ne!(status(&core), "canceled");
        // A request RomM only forgot, after days, is not a canceled one.
        core.downloads
            .cancel(&or_empty(core.downloads.list()[0].get("id")));
        let mut old = request("r4", 7);
        old["updated_at"] = json!("2026-01-02T03:04:05Z");
        lock(&romm).requests.push(old);
        core.requests.turn_with(&core, true, start);
        lock(&romm).requests.clear();
        assert!(!core.requests.turn_with(&core, true, start));
        assert_ne!(status(&core), "canceled");
        assert_eq!(lock(&romm).reports.len(), 1);
        lock(&romm).slow = false;
    }

    #[test]
    fn a_report_romm_does_not_answer_is_kept() {
        let (core, romm, games) = paired("unreported");
        let start: Start = &|core, client, _| Ok(zelda(core, client, &games));
        lock(&romm).requests.push(request("r1", 7));
        core.requests.turn_with(&core, false, start);
        lock(&romm).broken = true;
        while lock(&core.requests.inbox).sent[0].again.is_none() {
            assert!(core.requests.turn_with(&core, false, start));
        }
        lock(&romm).broken = false;
        // Not again right away, and not a second download either.
        assert!(core.requests.turn_with(&core, true, start));
        assert_eq!(
            (lock(&romm).reports.len(), core.downloads.list().len()),
            (0, 1)
        );
        lock(&core.requests.inbox).sent[0].again = None;
        assert!(!core.requests.turn_with(&core, false, start));
        assert_eq!(lock(&romm).reports[0]["status"], "done");
    }

    #[test]
    fn only_a_machine_that_can_take_games_is_offered() {
        let (core, romm, _) = paired("offered");
        let state = |now: bool| {
            core.requests.turn_with(&core, now, &unused);
            or_empty(core.requests.answer(&core).get("state"))
        };
        let offered = || lock(&romm).device["capabilities"]["remote_install"].clone();
        assert_eq!((state(false).as_str(), offered()), ("on", json!(true)));
        // Turned off here: RomM stops listing it, and nothing is taken.
        let set = |on: bool| {
            let body = json!({"downloads": {"from_romm": on}});
            core.status.config().update(&body).unwrap();
        };
        let claims = lock(&romm).claims;
        set(false);
        assert_eq!((state(false).as_str(), offered()), ("off", json!(false)));
        assert_eq!(lock(&romm).claims, claims);
        assert_eq!(core.status.config().get()["downloads"]["concurrency"], 2);
        set(true);
        assert_eq!((state(false).as_str(), offered()), ("on", json!(true)));
        // Signed in with a password now: RomM knows the device, not as this.
        lock(&romm).bound = false;
        assert_eq!((state(true).as_str(), offered()), ("pair", json!(false)));
        lock(&romm).device["client_device_identifier"] = json!("another machine");
        let auth = json!({"mode": "password", "username": "james", "password": "x"});
        let config = core.status.config();
        config
            .update_server("srv1", &json!({"auth": auth}))
            .unwrap();
        assert_eq!(
            state(false),
            "pair",
            "a new sign-in is looked at right away"
        );
        lock(&romm).beat = json!({"DEVICE_INSTALL": {"ENABLED": false}});
        assert_eq!(state(true), "disabled");
        lock(&romm).beat = json!({"SYSTEM": {"VERSION": "5.3.0"}});
        assert_eq!(state(true), "old");
    }

    #[test]
    fn nothing_is_asked_before_the_first_setup_is_done() {
        let (core, romm, _) = paired("setup");
        let body = json!({"setup": {"finished": false}});
        core.status.config().update(&body).unwrap();
        assert!(!core.requests.turn_with(&core, true, &unused));
        assert_eq!(core.requests.answer(&core)["state"], "unknown");
        let romm = lock(&romm);
        assert_eq!(romm.claims, 0);
        assert_eq!(romm.device["capabilities"], json!({"other": true}));
    }
}
