//! Controllers for Big Picture, read from the kernel.
//!
//! WebKitGTK reads controllers through libmanette, and the AppImage carries
//! Ubuntu 22.04's: a controller it has no mapping for, a Switch Pro for one,
//! has a dead d-pad there.  The kernel gives every controller the same codes,
//! so on Linux the page pulls presses from here (`/api/pad/edges`).  WebView2
//! needs no help.  Devices are only read while a page asks.

#![cfg_attr(not(target_os = "linux"), allow(dead_code))]

use std::collections::{BTreeMap, HashSet, VecDeque};
use std::sync::{Arc, Condvar, Mutex, MutexGuard, PoisonError};
use std::time::{Duration, Instant};

use serde_json::{json, Value};

const EV_KEY: u16 = 1;
const EV_ABS: u16 = 3;
const ABS_X: u16 = 0;
const ABS_Y: u16 = 1;
const ABS_HAT0X: u16 = 0x10;
const ABS_HAT0Y: u16 = 0x11;
const BTN_SELECT: u16 = 0x13a;
const BTN_START: u16 = 0x13b;

/// Presses kept for a page that is slow to ask.
const KEEP: usize = 32;
/// A press older than this is not acted on: the person has moved on.
const STALE: Duration = Duration::from_secs(2);
/// Reading ends when no page has asked for this long.
#[cfg(target_os = "linux")]
const UNASKED: Duration = Duration::from_secs(5);
#[cfg(target_os = "linux")]
const RESCAN: Duration = Duration::from_secs(2);

/// One event: type, code and value.
type Event = (u16, u16, i32);

/// What is held on one device, so that a held button counts once.
#[derive(Default)]
struct Held {
    buttons: HashSet<u16>,
    /// The direction each stick, hat or d-pad button points in.
    directions: BTreeMap<(u16, u16), &'static str>,
}

impl Held {
    /// The presses one event makes, in the page's names (`padIntent.ts`).
    /// `range` is the device's own lowest and highest value for an axis.
    fn feed(&mut self, event: Event, kind: &str, range: (i32, i32)) -> Option<&'static str> {
        let (class, code, value) = event;
        if class == EV_ABS {
            let sign = match code {
                ABS_HAT0X | ABS_HAT0Y => value.signum(),
                // A quarter of the throw either side of the centre is drift.
                ABS_X | ABS_Y => {
                    let (low, high) = (i64::from(range.0), i64::from(range.1));
                    let off = i64::from(value) * 2 - (low + high);
                    if off.abs() * 2 <= high - low {
                        0
                    } else {
                        off.signum() as i32
                    }
                }
                _ => return None,
            };
            let sideways = code == ABS_X || code == ABS_HAT0X;
            let to = match (sign, sideways) {
                (0, _) => None,
                (-1, true) => Some("left"),
                (_, true) => Some("right"),
                (-1, false) => Some("up"),
                (_, false) => Some("down"),
            };
            return self.point((class, code), to);
        }
        if class != EV_KEY {
            return None;
        }
        let down = value != 0;
        let way = match code {
            0x220 => Some("up"),
            0x221 => Some("down"),
            0x222 => Some("left"),
            0x223 => Some("right"),
            _ => None,
        };
        if way.is_some() {
            return self.point((class, code), way.filter(|_| down));
        }
        let changed = if down {
            self.buttons.insert(code)
        } else {
            self.buttons.remove(&code)
        };
        if !changed {
            return None;
        }
        let nintendo = kind == "nintendo";
        match code {
            BTN_SELECT | BTN_START if down => {
                if self.buttons.contains(&BTN_SELECT) && self.buttons.contains(&BTN_START) {
                    Some("exit")
                } else if code == BTN_START {
                    Some("start")
                } else {
                    Some("other")
                }
            }
            0x136 => down.then_some("lb"),
            0x137 => down.then_some("rb"),
            // A tap and a hold of these differ, so the page gets both ends.
            // Below, above, left and right on a pad; Nintendo prints A and B
            // the other way round.  The first two are a joystick's buttons.
            0x130 | 0x131 | 0x120..=0x123 => {
                let first = code % 2 == 0;
                if first != (nintendo && code >= 0x130) {
                    Some(if down { "a" } else { "a-release" })
                } else {
                    Some(if down { "b-press" } else { "b-release" })
                }
            }
            // It has no part in Big Picture, but it ends the screensaver.
            0x120..=0x2ff => down.then_some("other"),
            _ => None,
        }
    }

    /// Two sources of one direction, a hat and a d-pad, are one press.  Letting
    /// go is told too: Big Picture walks a long list while a direction is held.
    fn point(&mut self, source: (u16, u16), to: Option<&'static str>) -> Option<&'static str> {
        let fresh = to.filter(|to| !self.directions.values().any(|held| held == to));
        let before = match to {
            Some(to) => self.directions.insert(source, to),
            None => self.directions.remove(&source),
        };
        let let_go = to.is_none()
            && before.is_some_and(|was| !self.directions.values().any(|held| *held == was));
        fresh.or(let_go.then_some("release"))
    }
}

#[derive(Default)]
struct Ring {
    edges: VecDeque<(u64, &'static str, Instant)>,
    last: u64,
    asked: Option<Instant>,
    reading: bool,
    /// How many devices are open.
    pads: usize,
}

#[derive(Default)]
struct Shared {
    ring: Mutex<Ring>,
    arrived: Condvar,
}

impl Shared {
    fn ring(&self) -> MutexGuard<'_, Ring> {
        self.ring.lock().unwrap_or_else(PoisonError::into_inner)
    }

    fn deliver(&self, name: &'static str, at: Instant) {
        let mut ring = self.ring();
        if ring.edges.len() == KEEP {
            ring.edges.pop_front();
        }
        ring.last += 1;
        let seq = ring.last;
        ring.edges.push_back((seq, name, at));
        self.arrived.notify_all();
    }
}

/// The presses the cabinet page pulls.
#[derive(Default)]
pub struct PadBridge(Arc<Shared>);

impl PadBridge {
    /// `GET /api/pad/edges`: the presses after `since`, waiting up to `wait`
    /// for one.
    pub fn poll(&self, since: u64, wait: Duration) -> Value {
        let until = Instant::now() + wait;
        let mut ring = self.0.ring();
        ring.asked = Some(Instant::now());
        // A cursor from before a restart of the app is ahead of this ring.
        let since = if since > ring.last { 0 } else { since };
        loop {
            let now = Instant::now();
            let edges: Vec<Value> = ring
                .edges
                .iter()
                .filter(|(seq, _, at)| *seq > since && now.duration_since(*at) < STALE)
                .map(|(seq, name, at)| {
                    json!({
                        "seq": seq, "name": name,
                        "age_ms": now.duration_since(*at).as_millis() as u64,
                    })
                })
                .collect();
            if !edges.is_empty() || now >= until {
                return json!({
                    "edges": edges, "cursor": ring.last, "bridge": true, "pads": ring.pads,
                });
            }
            ring = self
                .0
                .arrived
                .wait_timeout(ring, until - now)
                .unwrap_or_else(PoisonError::into_inner)
                .0;
        }
    }

    /// Read the controllers for as long as a page asks.  `wanted` names one
    /// device instead of every controller, and `kind` is what the settings say
    /// they are, or empty; while `busy` says yes a game has the controller and
    /// nothing is delivered.
    #[cfg(target_os = "linux")]
    pub fn start(&self, wanted: &str, kind: &str, busy: impl Fn() -> bool + Send + 'static) {
        {
            let mut ring = self.0.ring();
            ring.asked = Some(Instant::now());
            if std::mem::replace(&mut ring.reading, true) {
                return;
            }
        }
        let (shared, wanted, kind) = (self.0.clone(), wanted.to_string(), kind.to_string());
        let started = std::thread::Builder::new()
            .name("pads".to_string())
            .spawn(move || linux::read(&shared, &wanted, &kind, &busy));
        if started.is_err() {
            self.0.ring().reading = false;
        }
    }

    #[cfg(not(target_os = "linux"))]
    pub fn start(&self, _: &str, _: &str, _: impl Fn() -> bool + Send + 'static) {}
}

/// `pad` in the status: whether the page should ask, and what it would get.
pub fn status(enabled: bool, wanted: &str) -> Value {
    if !cfg!(target_os = "linux") || !enabled {
        return json!({"bridge": false, "pads": 0});
    }
    let root = std::path::Path::new("/sys/class/input");
    let names: Vec<String> = super::controllers::pads_at(root, wanted)
        .into_iter()
        .filter(|pad| std::fs::File::open(&pad.path).is_ok())
        .map(|pad| pad.name)
        .collect();
    let note = if names.is_empty() && !wanted.is_empty() {
        format!("No controller named \u{201c}{wanted}\u{201d} is connected.")
    } else {
        String::new()
    };
    json!({"bridge": true, "pads": names.len(), "names": names, "note": note})
}

#[cfg(target_os = "linux")]
mod linux {
    use super::*;
    use crate::domain::controllers::pads_at;
    use std::fs::File;
    use std::io::Read;
    use std::os::fd::AsRawFd;
    use std::os::unix::fs::OpenOptionsExt;
    use std::path::Path;

    struct Device {
        path: String,
        kind: String,
        file: File,
        held: Held,
        /// The lowest and highest value of the stick's two axes.
        ranges: [(i32, i32); 2],
    }

    impl Device {
        fn open(path: String, kind: String) -> std::io::Result<Device> {
            let file = File::options()
                .read(true)
                .custom_flags(libc::O_NONBLOCK)
                .open(&path)?;
            let ranges = [ABS_X, ABS_Y].map(|axis| {
                // EVIOCGABS: value, minimum, maximum, fuzz, flat, resolution.
                let mut info = [0_i32; 6];
                let request = 0x8018_4540_u32 + u32::from(axis);
                // SAFETY: the kernel writes the six numbers this array holds.
                let done =
                    unsafe { libc::ioctl(file.as_raw_fd(), request as _, info.as_mut_ptr()) };
                if done >= 0 && info[2] > info[1] {
                    (info[1], info[2])
                } else {
                    (-32768, 32767)
                }
            });
            Ok(Device {
                path,
                kind,
                file,
                held: Held::default(),
                ranges,
            })
        }

        /// Hand on what is waiting; `false` once the device is gone.
        fn drain(&mut self, emit: &mut dyn FnMut(&'static str)) -> bool {
            const SIZE: usize = std::mem::size_of::<libc::input_event>();
            let mut buffer = [0_u8; SIZE * 16];
            let count = match self.file.read(&mut buffer) {
                Ok(0) => return false,
                Ok(count) => count,
                Err(error) => return error.kind() == std::io::ErrorKind::WouldBlock,
            };
            for at in 0..count / SIZE {
                let record = &buffer[at * SIZE..][..SIZE];
                // The time comes first; type, code and value end the record.
                let end = &record[SIZE - 8..];
                let event = (
                    u16::from_ne_bytes([end[0], end[1]]),
                    u16::from_ne_bytes([end[2], end[3]]),
                    i32::from_ne_bytes([end[4], end[5], end[6], end[7]]),
                );
                if event.0 == 0 && event.1 == 3 {
                    // SYN_DROPPED: a release may be among what was lost.
                    self.held = Held::default();
                    emit("release");
                    continue;
                }
                let range = self.ranges[usize::from(event.1 == ABS_Y)];
                if let Some(name) = self.held.feed(event, &self.kind, range) {
                    emit(name);
                }
            }
            true
        }
    }

    pub fn read(shared: &Shared, wanted: &str, kind: &str, busy: &dyn Fn() -> bool) {
        let mut devices: Vec<Device> = Vec::new();
        let mut refused: HashSet<String> = HashSet::new();
        let mut scanned: Option<Instant> = None;
        loop {
            {
                let mut ring = shared.ring();
                if ring.asked.is_none_or(|at| at.elapsed() > UNASKED) {
                    ring.reading = false;
                    ring.pads = 0;
                    return;
                }
                ring.pads = devices.len();
            }
            if scanned.is_none_or(|at| at.elapsed() >= RESCAN) {
                scanned = Some(Instant::now());
                for pad in pads_at(Path::new("/sys/class/input"), wanted) {
                    if devices.iter().any(|device| device.path == pad.path) {
                        continue;
                    }
                    let path = pad.path.clone();
                    let kind = if kind.is_empty() { &pad.kind } else { kind };
                    match Device::open(pad.path, kind.to_string()) {
                        Ok(device) => {
                            println!("rommarcade: pad: reading {} ({path})", pad.name);
                            refused.remove(&path);
                            devices.push(device);
                        }
                        // A new device is closed to us for a moment.
                        Err(error) if refused.insert(path.clone()) => {
                            println!("rommarcade: pad: cannot open {path}: {error}");
                        }
                        Err(_) => {}
                    }
                }
            }
            let mut waits: Vec<_> = devices
                .iter()
                .map(|device| libc::pollfd {
                    fd: device.file.as_raw_fd(),
                    events: libc::POLLIN,
                    revents: 0,
                })
                .collect();
            // SAFETY: a valid array of the length given, open for the call.
            let ready = unsafe { libc::poll(waits.as_mut_ptr(), waits.len() as libc::nfds_t, 250) };
            if ready <= 0 {
                continue;
            }
            let at = Instant::now();
            let mut waits = waits.into_iter();
            devices.retain_mut(|device| {
                if waits.next().is_none_or(|wait| wait.revents == 0) {
                    return true;
                }
                let stays = device.drain(&mut |name| {
                    if !busy() {
                        shared.deliver(name, at);
                    }
                });
                if !stays {
                    shared.deliver("release", at);
                    println!("rommarcade: pad: {} is gone", device.path);
                }
                stays
            });
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const WIDE: (i32, i32) = (-32768, 32767);

    fn feed(held: &mut Held, kind: &str, events: &[Event]) -> Vec<&'static str> {
        let mut out = Vec::new();
        for event in events {
            out.extend(held.feed(*event, kind, WIDE));
        }
        out
    }

    #[test]
    fn a_press_counts_once_and_a_and_b_report_both_ends() {
        let mut held = Held::default();
        let events = [(1, 0x130, 1), (1, 0x130, 2), (1, 0x130, 0), (1, 0x130, 1)];
        assert_eq!(feed(&mut held, "xbox", &events), ["a", "a-release", "a"]);
        let events = [(1, 0x131, 1), (1, 0x131, 2), (1, 0x131, 0), (1, 0x131, 0)];
        assert_eq!(feed(&mut held, "xbox", &events), ["b-press", "b-release"]);
        let events = [(1, 0x136, 1), (1, 0x137, 1), (1, 0x136, 0), (1, 30, 1)];
        assert_eq!(feed(&mut held, "xbox", &events), ["lb", "rb"]);
        // X, and the trigger of a pad that has it as a button.
        let events = [(1, 0x133, 1), (1, 0x133, 0), (1, 0x138, 1)];
        assert_eq!(feed(&mut held, "xbox", &events), ["other", "other"]);
    }

    #[test]
    fn a_pad_with_direction_buttons_and_no_hat_moves() {
        // The device of #370: every direction, then A.
        let codes = [0x220, 0x221, 0x222, 0x223, 0x130];
        let events: Vec<Event> = codes
            .iter()
            .flat_map(|code| [(1, *code, 1), (1, *code, 2), (1, *code, 0)])
            .collect();
        assert_eq!(
            feed(&mut Held::default(), "generic", &events),
            [
                "up",
                "release",
                "down",
                "release",
                "left",
                "release",
                "right",
                "release",
                "a",
                "a-release"
            ]
        );
    }

    #[test]
    fn a_hat_and_a_direction_button_held_together_are_one_press() {
        let mut held = Held::default();
        let events = [(1, 0x221, 1), (3, 0x11, 1), (1, 0x221, 0), (3, 0x11, 0)];
        assert_eq!(feed(&mut held, "xbox", &events), ["down", "release"]);
        let events = [(3, 0x10, -1), (3, 0x10, -1), (3, 0x10, 1)];
        assert_eq!(feed(&mut held, "xbox", &events), ["left", "right"]);
    }

    #[test]
    fn a_stick_is_judged_by_its_own_range() {
        let mut held = Held::default();
        let small = (0, 255);
        let mut at = |code, value| held.feed((3, code, value), "arcade", small);
        assert_eq!(at(ABS_X, 128), None);
        assert_eq!(at(ABS_X, 255), Some("right"));
        assert_eq!(at(ABS_X, 250), None);
        assert_eq!(at(ABS_X, 0), Some("left"));
        assert_eq!(at(ABS_Y, 0), Some("up"));
        assert_eq!(at(ABS_Y, 140), Some("release"));
        assert_eq!(at(ABS_Y, 140), None);
        assert_eq!(at(2, 255), None, "a trigger is no direction");
        // An axis at the ends of what an integer holds must not overflow.
        let all = (i32::MIN, i32::MAX);
        assert_eq!(held.feed((3, ABS_X, i32::MAX), "", all), Some("right"));
    }

    #[test]
    fn nintendo_and_joystick_buttons_follow_their_labels() {
        let events = [(1, 0x131, 1), (1, 0x130, 1), (1, 0x130, 0)];
        assert_eq!(
            feed(&mut Held::default(), "nintendo", &events),
            ["a", "b-press", "b-release"]
        );
        let events = [(1, 0x120, 1), (1, 0x121, 1), (1, 0x121, 0)];
        assert_eq!(
            feed(&mut Held::default(), "arcade", &events),
            ["a", "b-press", "b-release"]
        );
    }

    #[test]
    fn select_and_start_together_leave() {
        let mut held = Held::default();
        let events = [(1, BTN_SELECT, 1), (1, BTN_START, 1), (1, BTN_START, 0)];
        assert_eq!(feed(&mut held, "xbox", &events), ["other", "exit"]);
        let events = [(1, BTN_SELECT, 0), (1, BTN_START, 1), (1, BTN_START, 2)];
        assert_eq!(feed(&mut held, "xbox", &events), ["start"]);
    }

    fn names(answer: &Value) -> Vec<&str> {
        let edges = answer["edges"].as_array().unwrap();
        edges
            .iter()
            .filter_map(|row| row["name"].as_str())
            .collect()
    }

    #[test]
    fn the_page_gets_each_press_once_and_no_old_ones() {
        let bridge = PadBridge::default();
        let now = Instant::now();
        if let Some(old) = now.checked_sub(STALE) {
            bridge.0.deliver("exit", old);
        }
        bridge.0.deliver("a", now);
        bridge.0.deliver("up", now);
        let answer = bridge.poll(0, Duration::ZERO);
        assert_eq!(names(&answer), ["a", "up"]);
        let cursor = answer["cursor"].as_u64().unwrap();
        assert!(names(&bridge.poll(cursor, Duration::ZERO)).is_empty());
        assert_eq!(names(&bridge.poll(cursor + 9, Duration::ZERO)).len(), 2);
        for _ in 0..KEEP {
            bridge.0.deliver("down", now);
        }
        assert_eq!(names(&bridge.poll(0, Duration::ZERO)).len(), KEEP);
    }

    #[test]
    fn a_waiting_page_hears_of_a_press_at_once() {
        let bridge = PadBridge::default();
        let shared = bridge.0.clone();
        let press = std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(30));
            shared.deliver("a", Instant::now());
        });
        let started = Instant::now();
        assert_eq!(names(&bridge.poll(0, Duration::from_secs(20))), ["a"]);
        assert!(started.elapsed() < Duration::from_secs(10));
        press.join().unwrap();
    }

    #[test]
    fn a_device_the_settings_name_and_nobody_has_is_said() {
        assert_eq!(status(false, "")["bridge"], false);
        let status = status(true, "No such pad 4711");
        assert_eq!(status["pads"], 0);
        if cfg!(target_os = "linux") {
            assert!(status["note"]
                .as_str()
                .unwrap()
                .contains("No such pad 4711"));
        }
    }
}
