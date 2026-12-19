//! Sidecar supervisor: spawns the bundled Python service, waits for its
//! ready-file handshake, reports backend state and returns the window to the
//! embedded bundle when the service dies (#459).
//!
//! The state machine (`BackendState`) is separated from the process plumbing
//! so the transitions — absent, starting, ready, failed, retry — are unit
//! tested without a Tauri runtime.  `app_status` copies `BackendState::view()`
//! out; `backend_error` non-null is the only State B trigger, and
//! `backend` alone decides State A vs B.

use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, ExitStatus, Stdio};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use serde::Deserialize;
use tauri::{AppHandle, Manager};

use crate::front::Front;

/// How long the supervisor waits for the ready file and a status probe.
pub const READY_TIMEOUT: Duration = Duration::from_secs(10);
const POLL_INTERVAL: Duration = Duration::from_millis(50);
const MONITOR_INTERVAL: Duration = Duration::from_millis(150);
const CONNECT_TIMEOUT: Duration = Duration::from_millis(300);
const READ_TIMEOUT: Duration = Duration::from_secs(2);
/// A retry command waits this long past the probe deadline before returning
/// the still-starting state; the watcher owns the actual deadline.
const RETRY_WAIT_CAP: Duration = Duration::from_secs(12);
const EXPECTED_PRODUCT: &str = "RomMArcade";
const SIDECAR_BINARY: &str = if cfg!(windows) {
    "RomMArcadeSidecar.exe"
} else {
    "RomMArcadeSidecar"
};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Backend {
    Bundled,
    Absent,
}

impl Backend {
    pub fn as_str(self) -> &'static str {
        match self {
            Backend::Bundled => "bundled",
            Backend::Absent => "absent",
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Phase {
    Absent,
    Starting,
    Ready { port: u16 },
    Failed { reason: String },
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct BackendState {
    pub backend: Backend,
    pub phase: Phase,
    pub log_path: Option<String>,
    pub generation: u64,
}

/// What `app_status` copies out of the state machine.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct BackendView {
    pub backend: String,
    pub backend_error: Option<String>,
    pub log_path: Option<String>,
}

impl BackendView {
    pub fn absent() -> Self {
        Self {
            backend: Backend::Absent.as_str().to_string(),
            backend_error: None,
            log_path: None,
        }
    }
}

impl BackendState {
    /// `has_payload` is whether this build carries the sidecar binary.  A build
    /// without one is State A (`absent`) from the first frame; a build with
    /// one starts in `starting` until the probe settles.
    pub fn initial(has_payload: bool) -> Self {
        if has_payload {
            Self {
                backend: Backend::Bundled,
                phase: Phase::Starting,
                log_path: None,
                generation: 0,
            }
        } else {
            Self {
                backend: Backend::Absent,
                phase: Phase::Absent,
                log_path: None,
                generation: 0,
            }
        }
    }

    pub fn view(&self) -> BackendView {
        BackendView {
            backend: self.backend.as_str().to_string(),
            backend_error: match &self.phase {
                Phase::Failed { reason } => Some(reason.clone()),
                _ => None,
            },
            log_path: self.log_path.clone(),
        }
    }

    /// Start an attempt (first spawn or retry).  Every attempt gets a fresh
    /// generation so a watcher thread from a previous child can tell that its
    /// observations are stale and must not report into the new state.
    pub fn begin_attempt(&mut self) -> u64 {
        self.phase = Phase::Starting;
        self.log_path = None;
        self.generation += 1;
        self.generation
    }

    pub fn mark_ready(&mut self, port: u16, log_path: Option<String>) {
        self.phase = Phase::Ready { port };
        self.log_path = log_path;
    }

    pub fn mark_failed(&mut self, reason: impl Into<String>) {
        self.phase = Phase::Failed {
            reason: reason.into(),
        };
    }

    pub fn is_current(&self, generation: u64) -> bool {
        self.generation == generation
    }

    /// Whether the attempt has produced an outcome `app_status` can report
    /// without the frontend needing to wait for a transition.
    pub fn is_settled(&self) -> bool {
        !matches!(self.phase, Phase::Starting)
    }
}

/// A child that exited normally names its code; one killed by a signal has no
/// code, which is reported without inventing a number.
pub fn exited_reason(code: Option<i32>) -> String {
    match code {
        Some(code) => format!("sidecar exited with code {code}"),
        None => "sidecar exited unexpectedly".to_string(),
    }
}

pub fn no_ready_file_reason() -> String {
    format!("no ready file within {}s", READY_TIMEOUT.as_secs())
}

pub fn unexpected_product_reason() -> String {
    "service answered /api/status with an unexpected product".to_string()
}

pub fn port_did_not_answer_reason(port: u16) -> String {
    format!("ready file names port {port} but the port did not answer")
}

#[derive(Debug, Deserialize)]
struct ReadyFile {
    port: u16,
    #[serde(default)]
    log_path: Option<String>,
}

fn read_ready_file(path: &Path) -> Option<ReadyFile> {
    let text = std::fs::read_to_string(path).ok()?;
    serde_json::from_str(&text).ok()
}

enum Probe {
    Answer(String),
    NoAnswer,
}

/// One HTTP/1.1 GET against the loopback service with the ready-file port.
/// Only enough HTTP for `/api/status`: headers for `Content-Length`, then
/// exactly that many body bytes, so a keep-alive answer cannot hang the probe.
fn probe_status(port: u16) -> Probe {
    let address = SocketAddr::from(([127, 0, 0, 1], port));
    let Ok(mut stream) = TcpStream::connect_timeout(&address, CONNECT_TIMEOUT) else {
        return Probe::NoAnswer;
    };
    let _ = stream.set_read_timeout(Some(READ_TIMEOUT));
    let _ = stream.set_write_timeout(Some(READ_TIMEOUT));
    let request = format!(
        "GET /api/status HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nAccept: application/json\r\nConnection: close\r\n\r\n"
    );
    if stream.write_all(request.as_bytes()).is_err() {
        return Probe::NoAnswer;
    }
    let Some((head, body)) = read_http_response(&mut stream) else {
        return Probe::NoAnswer;
    };
    let Some(status_line) = head.lines().next() else {
        return Probe::NoAnswer;
    };
    if !status_line.contains(" 200 ") {
        return Probe::NoAnswer;
    }
    let Ok(value) = serde_json::from_slice::<serde_json::Value>(&body) else {
        return Probe::NoAnswer;
    };
    match value.get("product").and_then(|item| item.as_str()) {
        Some(product) => Probe::Answer(product.to_string()),
        None => Probe::NoAnswer,
    }
}

fn read_http_response(stream: &mut TcpStream) -> Option<(String, Vec<u8>)> {
    let mut buffer = Vec::new();
    let mut chunk = [0u8; 1024];
    let header_end = loop {
        let read = stream.read(&mut chunk).ok()?;
        if read == 0 {
            return None;
        }
        buffer.extend_from_slice(&chunk[..read]);
        if let Some(position) = find_bytes(&buffer, b"\r\n\r\n") {
            break position + 4;
        }
        if buffer.len() > 64 * 1024 {
            return None;
        }
    };
    let head = String::from_utf8_lossy(&buffer[..header_end - 4]).to_string();
    let length = head.lines().find_map(|line| {
        let (name, value) = line.split_once(':')?;
        if name.trim().eq_ignore_ascii_case("content-length") {
            value.trim().parse::<usize>().ok()
        } else {
            None
        }
    })?;
    let mut body = buffer[header_end..].to_vec();
    while body.len() < length {
        let read = stream.read(&mut chunk).ok()?;
        if read == 0 {
            return None;
        }
        body.extend_from_slice(&chunk[..read]);
    }
    body.truncate(length);
    Some((head, body))
}

fn find_bytes(haystack: &[u8], needle: &[u8]) -> Option<usize> {
    haystack
        .windows(needle.len())
        .position(|window| window == needle)
}

enum PollExit {
    Running,
    Exited(ExitStatus),
    Stale,
}

struct Inner {
    state: BackendState,
    child: Option<Child>,
    /// Held open for as long as the shell lives: EOF on the sidecar's stdin
    /// is how it notices the parent went away, so dropping this would make a
    /// healthy sidecar shut itself down.
    stdin: Option<ChildStdin>,
    embedded_url: Option<String>,
    sidecar: Option<PathBuf>,
    /// The server the window loads; without one it loads the sidecar itself.
    front: Option<Arc<Front>>,
    temp_dir: PathBuf,
    /// When the operator session ends, for a sidecar that starts mid-session.
    operator_until: Option<Instant>,
}

/// One line of the parent channel: `operator <seconds left>`.
fn operator_line(until: Option<Instant>) -> String {
    let left = until
        .map(|until| until.saturating_duration_since(Instant::now()))
        .unwrap_or_default();
    format!("operator {:.3}\n", left.as_secs_f64())
}

impl Inner {
    fn send_operator(&mut self) {
        let line = operator_line(self.operator_until);
        if let Some(stdin) = self.stdin.as_mut() {
            // A dead sidecar is the watcher's to report.
            let _ = stdin
                .write_all(line.as_bytes())
                .and_then(|()| stdin.flush());
        }
    }
}

#[derive(Clone)]
pub struct Supervisor {
    inner: Arc<Mutex<Inner>>,
}

impl Supervisor {
    pub fn new(sidecar: Option<PathBuf>, embedded_url: Option<String>) -> Self {
        let has_payload = sidecar.as_ref().is_some_and(|path| path.is_file());
        Self {
            inner: Arc::new(Mutex::new(Inner {
                state: BackendState::initial(has_payload),
                child: None,
                stdin: None,
                embedded_url,
                sidecar: if has_payload { sidecar } else { None },
                front: None,
                temp_dir: std::env::temp_dir(),
                operator_until: None,
            })),
        }
    }

    fn lock(&self) -> std::sync::MutexGuard<'_, Inner> {
        self.inner
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    pub fn view(&self) -> BackendView {
        self.lock().state.view()
    }

    /// Tell the sidecar how long the operator session has left (zero is
    /// locked).  Its routes cannot see the Rust session, and its stdin is the
    /// one channel only this process can write to.
    pub fn share_operator(&self, left: Duration) {
        let mut inner = self.lock();
        inner.operator_until = (!left.is_zero()).then(|| Instant::now() + left);
        inner.send_operator();
    }

    /// Kill the current child and forget its handles.
    fn stop_child(&self) {
        let mut inner = self.lock();
        if let Some(mut child) = inner.child.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
        inner.stdin = None;
    }

    /// Record a failed attempt and make sure no process is left behind.
    fn fail_attempt(&self, generation: u64, reason: String) {
        let mut inner = self.lock();
        if !inner.state.is_current(generation) {
            return;
        }
        inner.state.mark_failed(reason);
        if let Some(mut child) = inner.child.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
        inner.stdin = None;
    }

    fn poll_exit(&self, generation: u64) -> PollExit {
        let mut inner = self.lock();
        if !inner.state.is_current(generation) {
            return PollExit::Stale;
        }
        match inner.child.as_mut() {
            Some(child) => match child.try_wait() {
                Ok(Some(status)) => PollExit::Exited(status),
                Ok(None) => PollExit::Running,
                Err(_) => PollExit::Stale,
            },
            None => PollExit::Stale,
        }
    }

    fn start_attempt(&self, app: &AppHandle, sidecar: &Path) -> u64 {
        let (generation, ready_file) = {
            let mut inner = self.lock();
            let generation = inner.state.begin_attempt();
            let ready_file = inner.temp_dir.join(format!(
                "rommarcade-sidecar-{}-{}.json",
                std::process::id(),
                generation
            ));
            let _ = std::fs::remove_file(&ready_file);
            (generation, ready_file)
        };
        match spawn_sidecar(sidecar, &ready_file) {
            Ok((child, stdin)) => {
                {
                    let mut inner = self.lock();
                    inner.child = Some(child);
                    inner.stdin = Some(stdin);
                    if inner.operator_until.is_some() {
                        inner.send_operator();
                    }
                }
                let supervisor = self.clone();
                let app = app.clone();
                let spawned = std::thread::Builder::new()
                    .name("sidecar-watch".to_string())
                    .spawn(move || watch(supervisor, app, generation, ready_file));
                if let Err(error) = spawned {
                    self.fail_attempt(
                        generation,
                        format!("could not start the service watcher: {error}"),
                    );
                }
                generation
            }
            Err(error) => {
                self.fail_attempt(
                    generation,
                    format!("could not start the bundled service: {error}"),
                );
                generation
            }
        }
    }

    /// Respawn the sidecar and wait for the probe to settle, then return the
    /// new state.  Callers should invoke this off the UI thread.
    pub fn retry(&self, app: &AppHandle) -> BackendView {
        let sidecar = {
            self.stop_child();
            self.lock().sidecar.clone()
        };
        let Some(sidecar) = sidecar else {
            return self.view();
        };
        let generation = self.start_attempt(app, &sidecar);
        let limit = Instant::now() + RETRY_WAIT_CAP;
        loop {
            {
                let inner = self.lock();
                if !inner.state.is_current(generation) || inner.state.is_settled() {
                    return inner.state.view();
                }
            }
            if Instant::now() >= limit {
                return self.view();
            }
            std::thread::sleep(POLL_INTERVAL);
        }
    }

    /// Kill the sidecar on window close and shell exit; bump the generation so
    /// watcher threads cannot report into a closing app.
    pub fn shutdown(&self) {
        let mut inner = self.lock();
        inner.state.generation += 1;
        if let Some(mut child) = inner.child.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
        inner.stdin = None;
    }
}

/// Locate the sidecar in the installed layout:
/// `<resource_dir>/sidecar/RomMArcadeSidecar[.exe]` (docs/building-tauri.md).
pub fn bundled_sidecar(app: &AppHandle) -> Option<PathBuf> {
    let resource_dir = app.path().resource_dir().ok()?;
    Some(resource_dir.join("sidecar").join(SIDECAR_BINARY))
}

/// Build the supervisor and, when the build carries the payload, start the
/// first attempt.  Call once from `setup`; the returned value is managed so
/// `app_status` and `backend_retry` can see it.
pub fn start(app: &AppHandle, front: Option<Arc<Front>>) -> Supervisor {
    // Captured before the first navigation so the return trip does not
    // hard-code the embedded scheme (`tauri://localhost/` on Linux,
    // `http://tauri.localhost/` on Windows).
    let embedded_url = app
        .get_webview_window("main")
        .and_then(|window| window.url().ok().map(|url| url.to_string()));
    let sidecar = bundled_sidecar(app).filter(|path| path.is_file());
    let supervisor = Supervisor::new(sidecar, embedded_url);
    supervisor.lock().front = front;
    let payload = {
        let inner = supervisor.lock();
        if inner.state.backend == Backend::Bundled {
            inner.sidecar.clone()
        } else {
            None
        }
    };
    if let Some(path) = payload {
        supervisor.start_attempt(app, &path);
    }
    supervisor
}

fn spawn_sidecar(path: &Path, ready_file: &Path) -> std::io::Result<(Child, ChildStdin)> {
    let mut command = Command::new(path);
    command
        .arg("--port")
        .arg("0")
        .arg("--ready-file")
        .arg(ready_file)
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        command.creation_flags(CREATE_NO_WINDOW);
    }
    let mut child = command.spawn()?;
    let stdin = child
        .stdin
        .take()
        .ok_or_else(|| std::io::Error::other("sidecar stdin pipe is unavailable"))?;
    Ok((child, stdin))
}

fn watch(supervisor: Supervisor, app: AppHandle, generation: u64, ready_file: PathBuf) {
    let deadline = Instant::now() + READY_TIMEOUT;
    let mut ready_port: Option<u16> = None;

    loop {
        match supervisor.poll_exit(generation) {
            PollExit::Stale => return,
            PollExit::Exited(status) => {
                supervisor.fail_attempt(generation, exited_reason(status.code()));
                return;
            }
            PollExit::Running => {}
        }
        if ready_port.is_none() {
            if let Some(info) = read_ready_file(&ready_file) {
                ready_port = Some(info.port);
                let mut inner = supervisor.lock();
                if !inner.state.is_current(generation) {
                    return;
                }
                // The log path is known from the ready file before the probe
                // answers, so a failed probe can still point at its log.
                if info.log_path.is_some() {
                    inner.state.log_path = info.log_path;
                }
            }
        }
        if let Some(port) = ready_port {
            match probe_status(port) {
                Probe::Answer(product) if product == EXPECTED_PRODUCT => {
                    let url = {
                        let mut inner = supervisor.lock();
                        if !inner.state.is_current(generation) {
                            return;
                        }
                        let log_path = inner.state.log_path.clone();
                        inner.state.mark_ready(port, log_path);
                        match &inner.front {
                            Some(front) => {
                                front.set_sidecar(port);
                                front.url()
                            }
                            None => format!("http://127.0.0.1:{port}/"),
                        }
                    };
                    navigate(&app, &url);
                    monitor(supervisor, app, generation);
                    return;
                }
                Probe::Answer(_) => {
                    supervisor.fail_attempt(generation, unexpected_product_reason());
                    return;
                }
                Probe::NoAnswer => {}
            }
        }
        if Instant::now() >= deadline {
            let reason = match ready_port {
                Some(port) => port_did_not_answer_reason(port),
                None => no_ready_file_reason(),
            };
            supervisor.fail_attempt(generation, reason);
            return;
        }
        std::thread::sleep(POLL_INTERVAL);
    }
}

/// After a successful load, watch the child for as long as the shell lives.
/// An unexpected exit puts the window back on the embedded bundle, where
/// `app_status` now reports `backend_error` and the frontend paints State B.
fn monitor(supervisor: Supervisor, app: AppHandle, generation: u64) {
    loop {
        match supervisor.poll_exit(generation) {
            PollExit::Stale => return,
            PollExit::Exited(status) => {
                let reason = exited_reason(status.code());
                let embedded = {
                    let mut inner = supervisor.lock();
                    if !inner.state.is_current(generation) {
                        return;
                    }
                    inner.child = None;
                    inner.stdin = None;
                    inner.state.mark_failed(reason);
                    inner.embedded_url.clone()
                };
                if let Some(url) = embedded {
                    navigate(&app, &url);
                }
                return;
            }
            PollExit::Running => std::thread::sleep(MONITOR_INTERVAL),
        }
    }
}

fn navigate(app: &AppHandle, url: &str) {
    let Some(window) = app.get_webview_window("main") else {
        return;
    };
    match tauri::Url::parse(url) {
        Ok(parsed) => {
            if let Err(error) = window.navigate(parsed) {
                eprintln!("rommarcade: navigate to {url} failed: {error}");
            }
        }
        Err(error) => eprintln!("rommarcade: bad navigation url {url}: {error}"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn unique_ready_file(name: &str) -> PathBuf {
        let path = std::env::temp_dir().join(format!(
            "rommarcade-supervisor-test-{}-{name}.json",
            std::process::id()
        ));
        let _ = std::fs::remove_file(&path);
        path
    }

    #[test]
    fn the_operator_line_counts_down_and_reads_zero_when_locked() {
        assert_eq!(operator_line(None), "operator 0.000\n");
        assert_eq!(operator_line(Some(Instant::now())), "operator 0.000\n");
        let line = operator_line(Some(Instant::now() + Duration::from_secs(600)));
        let left: f64 = line
            .trim()
            .strip_prefix("operator ")
            .unwrap()
            .parse()
            .unwrap();
        assert!(left > 590.0 && left <= 600.0, "{line}");
    }

    #[test]
    fn absent_without_a_payload_and_starting_with_one() {
        let absent = BackendState::initial(false);
        assert_eq!(absent.phase, Phase::Absent);
        assert_eq!(
            absent.view(),
            BackendView {
                backend: "absent".to_string(),
                backend_error: None,
                log_path: None,
            }
        );

        let bundled = BackendState::initial(true);
        assert_eq!(bundled.phase, Phase::Starting);
        assert_eq!(bundled.view().backend, "bundled");
        assert_eq!(bundled.view().backend_error, None);
        assert!(!bundled.is_settled());
    }

    #[test]
    fn ready_reports_the_port_and_log_with_no_error() {
        let mut state = BackendState::initial(true);
        let generation = state.begin_attempt();
        assert_eq!(generation, 1);
        state.mark_ready(
            51234,
            Some("/home/user/.config/rommarcade/logs/app.log".to_string()),
        );
        assert_eq!(state.phase, Phase::Ready { port: 51234 });
        assert!(state.is_settled());
        let view = state.view();
        assert_eq!(view.backend, "bundled");
        assert_eq!(view.backend_error, None);
        assert_eq!(
            view.log_path.as_deref(),
            Some("/home/user/.config/rommarcade/logs/app.log")
        );
    }

    #[test]
    fn a_late_exit_fails_the_state_and_keeps_the_log_path() {
        let mut state = BackendState::initial(true);
        let generation = state.begin_attempt();
        state.mark_ready(51234, Some("/tmp/app.log".to_string()));
        state.mark_failed(exited_reason(Some(1)));
        let view = state.view();
        assert_eq!(view.backend, "bundled");
        assert_eq!(
            view.backend_error.as_deref(),
            Some("sidecar exited with code 1")
        );
        assert_eq!(view.log_path.as_deref(), Some("/tmp/app.log"));
        // The failure is visible until a retry or shutdown bumps the generation.
        assert!(state.is_current(generation));
        assert!(state.is_settled());
    }

    #[test]
    fn retry_returns_to_starting_with_a_new_generation() {
        let mut state = BackendState::initial(true);
        let first = state.begin_attempt();
        state.mark_ready(51234, Some("/tmp/app.log".to_string()));
        state.mark_failed(no_ready_file_reason());
        let second = state.begin_attempt();
        assert_eq!(second, first + 1);
        assert!(!state.is_current(first));
        assert!(state.is_current(second));
        assert_eq!(state.phase, Phase::Starting);
        assert!(!state.is_settled());
        let view = state.view();
        assert_eq!(view.backend, "bundled");
        assert_eq!(view.backend_error, None);
        assert_eq!(view.log_path, None);
    }

    #[test]
    fn reasons_are_cause_shaped() {
        assert_eq!(exited_reason(Some(1)), "sidecar exited with code 1");
        assert_eq!(exited_reason(None), "sidecar exited unexpectedly");
        assert_eq!(no_ready_file_reason(), "no ready file within 10s");
        assert_eq!(
            unexpected_product_reason(),
            "service answered /api/status with an unexpected product"
        );
        assert_eq!(
            port_did_not_answer_reason(51234),
            "ready file names port 51234 but the port did not answer"
        );
    }

    #[test]
    fn ready_file_yields_the_port_and_log_path() {
        let path = unique_ready_file("valid");
        std::fs::write(
            &path,
            r#"{"port": 51234, "pid": 42, "version": "0.21.12", "build": "abc1234", "log_path": "/tmp/app.log"}"#,
        )
        .unwrap();
        let parsed = read_ready_file(&path).expect("valid ready file");
        assert_eq!(parsed.port, 51234);
        assert_eq!(parsed.log_path.as_deref(), Some("/tmp/app.log"));
        let _ = std::fs::remove_file(&path);
    }

    #[test]
    fn a_missing_or_unreadable_ready_file_is_not_ready() {
        let missing = unique_ready_file("missing");
        assert!(read_ready_file(&missing).is_none());
        let invalid = unique_ready_file("invalid");
        std::fs::write(&invalid, "{\"pid\": 1}").unwrap();
        assert!(read_ready_file(&invalid).is_none());
        let _ = std::fs::remove_file(&invalid);
    }
}
