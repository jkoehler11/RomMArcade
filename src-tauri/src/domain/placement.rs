//! Open a game on the chosen display under KDE Plasma.
//!
//! A Wayland program cannot choose its screen, and most emulators have no
//! switch for it on X11 either: KWin opens them on whichever screen is active.
//! So KWin is asked.  A small script is loaded into it for as long as the game
//! runs; it hands over each new window's process id, and the windows of the
//! game, or of anything the game started, are sent to the display.

use std::path::Path;
use std::time::Duration;

use zbus::blocking::{connection, Connection, Proxy};
use zbus::interface;

const SCRIPT: &str = include_str!("placement.js");
const PLUGIN: &str = "rommarcade-placement";
const PATH: &str = "/org/rommarcade/Placement";
const KWIN: &str = "org.kde.KWin";

/// The parent of a process, from `/proc/<pid>/stat`.  The name in it may hold
/// spaces and brackets, so the fields are counted from the last one.
fn parent_of(pid: u32) -> Option<u32> {
    let stat = std::fs::read_to_string(format!("/proc/{pid}/stat")).ok()?;
    let fields = stat.rsplit_once(')')?.1;
    fields.split_whitespace().nth(1)?.parse().ok()
}

/// Whether `pid` is `root` or was started, at any depth, by it.
fn descends(pid: u32, root: u32, parent: impl Fn(u32) -> Option<u32>) -> bool {
    let mut at = pid;
    // A bound, as ids can be reused while the chain is read.
    for _ in 0..64 {
        if at == root {
            return true;
        }
        match parent(at) {
            Some(next) if next > 1 => at = next,
            _ => return false,
        }
    }
    false
}

struct Owner {
    root: u32,
}

#[interface(name = "org.rommarcade.Placement")]
impl Owner {
    /// Text, because a script's number may arrive as any of D-Bus's types.
    fn owns(&self, pid: &str) -> bool {
        pid.parse()
            .is_ok_and(|pid| descends(pid, self.root, parent_of))
    }
}

/// An output or bus name, as neither can hold what would end a script string.
fn plain(name: &str) -> bool {
    !name.is_empty()
        && name
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || "-_.:".contains(c))
}

fn script_for(output: &str, service: &str) -> Option<String> {
    (plain(output) && plain(service)).then(|| {
        SCRIPT
            .replace("@OUTPUT@", output)
            .replace("@SERVICE@", service)
            .replace("@PATH@", PATH)
    })
}

/// The script in KWin; dropping it takes the script out again.
pub struct Placement {
    bus: Connection,
}

impl Placement {
    /// Send the windows of the process `root` to `output`.  `None` when the
    /// desktop is not KWin, or will not have the script.
    pub fn start(output: &str, root: u32, data_dir: &Path) -> Option<Self> {
        match Self::load(output, root, data_dir) {
            Ok(placement) => placement,
            Err(error) => {
                eprintln!("rommarcade: the game could not be placed on {output}: {error}");
                None
            }
        }
    }

    fn load(output: &str, root: u32, data_dir: &Path) -> zbus::Result<Option<Self>> {
        let bus = connection::Builder::session()?
            .method_timeout(Duration::from_secs(3))
            .serve_at(PATH, Owner { root })?
            .build()?;
        let names = zbus::blocking::fdo::DBusProxy::new(&bus)?;
        if !names.name_has_owner(KWIN.try_into()?)? {
            return Ok(None);
        }
        let service = bus.unique_name().map(|name| name.to_string());
        let Some(script) = script_for(output, &service.unwrap_or_default()) else {
            return Ok(None);
        };
        let file = data_dir.join("launch-display.js");
        super::saves::write_atomic(&file, script.as_bytes())
            .map_err(|error| zbus::Error::Failure(error.to_string()))?;
        let placement = Self { bus };
        // One left by a RomMArcade that was killed.
        placement.unload();
        let path = file.to_string_lossy();
        let id: i32 = placement
            .scripting()?
            .call("loadScript", &(path.as_ref(), PLUGIN))?;
        if id < 0 {
            return Err(zbus::Error::Failure("KWin refused the script".into()));
        }
        Proxy::new(
            &placement.bus,
            KWIN,
            format!("/Scripting/Script{id}"),
            "org.kde.kwin.Script",
        )?
        .call::<_, _, ()>("run", &())?;
        Ok(Some(placement))
    }

    fn scripting(&self) -> zbus::Result<Proxy<'_>> {
        Proxy::new(&self.bus, KWIN, "/Scripting", "org.kde.kwin.Scripting")
    }

    fn unload(&self) {
        let _ = self
            .scripting()
            .and_then(|kwin| kwin.call::<_, _, bool>("unloadScript", &(PLUGIN,)));
    }
}

impl Drop for Placement {
    fn drop(&mut self) {
        self.unload();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_window_is_the_games_when_the_game_started_its_process() {
        // 10 started 20, which started 30; 40 is something else's.
        let parent = |pid| match pid {
            30 => Some(20),
            20 => Some(10),
            10 | 40 => Some(1),
            _ => None,
        };
        assert!(descends(10, 10, parent));
        assert!(descends(30, 10, parent));
        assert!(!descends(40, 10, parent));
        assert!(!descends(10, 20, parent));
        assert!(!descends(99, 10, parent));
        assert!(!descends(5, 10, |_| Some(5)));
    }

    #[test]
    fn a_real_child_is_found_through_proc() {
        let mut child = std::process::Command::new("sleep")
            .arg("30")
            .spawn()
            .unwrap();
        let owner = Owner {
            root: std::process::id(),
        };
        let owned = owner.owns(&child.id().to_string());
        let not = Owner { root: child.id() }.owns(&std::process::id().to_string());
        child.kill().unwrap();
        child.wait().unwrap();
        assert!(owned && !not);
        assert!(!owner.owns("") && !owner.owns("-1") && !owner.owns("1"));
    }

    #[test]
    fn the_script_is_filled_in_and_takes_no_odd_names() {
        let script = script_for("DP-3", ":1.42").unwrap();
        assert!(script.contains("wanted = \"DP-3\"") && script.contains("\":1.42\""));
        assert!(script.contains(PATH) && !script.contains("\"@"));
        assert!(script_for("DP\"-3", ":1.42").is_none());
        assert!(script_for("", ":1.42").is_none() && script_for("DP-3", "").is_none());
    }

    /// Needs a KWin session: starts `PLACEMENT_COMMAND`, sends it to
    /// `PLACEMENT_OUTPUT` and leaves it there for some seconds to be looked at.
    #[test]
    #[ignore]
    fn a_program_opens_on_the_output_in_a_live_kwin() {
        let command = std::env::var("PLACEMENT_COMMAND").unwrap();
        let output = std::env::var("PLACEMENT_OUTPUT").unwrap();
        let mut child = std::process::Command::new("sh")
            .args(["-c", &format!("exec {command}")])
            .spawn()
            .unwrap();
        let placement = Placement::start(&output, child.id(), &std::env::temp_dir());
        assert!(placement.is_some());
        std::thread::sleep(Duration::from_secs(6));
        drop(placement);
        child.kill().unwrap();
        child.wait().unwrap();
    }
}
