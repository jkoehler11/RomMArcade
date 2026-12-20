//! What could keep an installed game from starting, and what its emulator
//! printed the last time.

use std::io::{Read, Seek, SeekFrom};
use std::path::Path;

use serde_json::{json, Value};

use super::romm::quote_segment;

const LOG_TAIL: u64 = 512 * 1024;
const LOG_LINES: usize = 12;
const LOW_DISK: u64 = 2 * 1024 * 1024 * 1024;

fn text(row: &Value, key: &str) -> String {
    row[key].as_str().unwrap_or("").to_string()
}

fn names(row: &Value, key: &str) -> Vec<String> {
    let rows = row[key].as_array().into_iter().flatten();
    rows.filter_map(Value::as_str)
        .filter(|name| !name.is_empty())
        .map(String::from)
        .collect()
}

fn check(level: &str, title: impl Into<String>, detail: impl Into<String>) -> Value {
    json!({"level": level, "title": title.into(), "detail": detail.into()})
}

fn with_fix(mut check: Value, label: &str, to: &str) -> Value {
    check["fix"] = json!({"label": label, "to": to});
    check
}

/// The command in a launch's first line: `--- 2026-12-19 10:00:00 rommarcade: …`.
fn launch_command(line: &str) -> Option<&str> {
    let (stamp, command) = line.strip_prefix("--- ")?.split_once(" rommarcade: ")?;
    let shape: String = stamp
        .chars()
        .map(|c| if c.is_ascii_digit() { '0' } else { c })
        .collect();
    (shape == "0000-00-00 00:00:00").then_some(command)
}

/// What the last launch of this game printed.
fn last_output(log: &Path, needles: &[String]) -> Vec<String> {
    let read = || -> std::io::Result<String> {
        let mut file = std::fs::File::open(log)?;
        let size = file.metadata()?.len();
        file.seek(SeekFrom::Start(size.saturating_sub(LOG_TAIL)))?;
        let mut bytes = Vec::new();
        file.read_to_end(&mut bytes)?;
        Ok(String::from_utf8_lossy(&bytes).into_owned())
    };
    let log = read().unwrap_or_default();
    let (mut ours, mut lines) = (false, Vec::new());
    for line in log.lines() {
        if let Some(command) = launch_command(line) {
            ours = needles
                .iter()
                .any(|needle| !needle.is_empty() && command.contains(needle.as_str()));
            if ours {
                lines.clear();
            }
        } else if ours && !line.trim().is_empty() {
            lines.push(line.trim_end().to_string());
        }
    }
    lines.split_off(lines.len().saturating_sub(LOG_LINES))
}

/// A line that says why it would not start.
fn complaint(lines: &[String]) -> Option<Value> {
    const MISSING: [&str; 9] = [
        "error while loading shared libraries",
        "cannot open shared object file",
        "status=missing",
        "no executable found",
        "could not find",
        "couldn't find",
        "not found",
        "no such file",
        " missing",
    ];
    lines.iter().rev().find_map(|line| {
        let low = line.to_lowercase();
        let says = |part: &str| low.contains(part);
        if says("glibc_") && says("not found") {
            return Some(check(
                "bad",
                "Its Linux build needs a newer Linux",
                "It was built for a newer system library than this computer has. \
                 Update the system or choose a Linux build for an older system.",
            ));
        }
        if says("required extensions are missing")
            || says("missing required extension: vk_")
            || says("unable to create instance")
        {
            return Some(check(
                "bad",
                "The graphics driver can't run it",
                "Vulkan could not start with the parts this game needs. \
                 Update the graphics driver from its maker.",
            ));
        }
        let detail: String = line.trim().chars().take(300).collect();
        MISSING
            .iter()
            .any(|part| says(part))
            .then(|| check("bad", "It says something it needs is missing", detail))
    })
}

fn file_checks(path: &str, out: &mut Vec<Value>) {
    let at = Path::new(path);
    if path.is_empty() || !at.exists() {
        let detail = if path.is_empty() {
            "No install path is recorded for this game."
        } else {
            path
        };
        out.push(check("bad", "Its game files aren't there anymore", detail));
        return;
    }
    let readable = if at.is_dir() {
        std::fs::read_dir(at).is_ok()
    } else {
        std::fs::File::open(at).is_ok()
    };
    out.push(if readable {
        check("ok", "Its game files are there", path)
    } else {
        check("bad", "Its game file can't be read", path)
    });
    let folder = if at.is_dir() {
        at
    } else {
        at.parent().unwrap_or(Path::new("."))
    };
    let shown = folder.display();
    let probe = folder.join(".rommarcade-write-test");
    out.push(match std::fs::write(&probe, b"ok") {
        Ok(()) => check(
            "ok",
            "RomMArcade can write to the game folder",
            shown.to_string(),
        ),
        Err(error) => check(
            "bad",
            "RomMArcade can't write to the game folder",
            format!("{error}. Saves and settings may fail in {shown}."),
        ),
    });
    let _ = std::fs::remove_file(probe);
    if let Some(free) = fs4::available_space(folder)
        .ok()
        .filter(|free| *free < LOW_DISK)
    {
        out.push(check(
            "warn",
            "The drive is nearly full",
            format!(
                "{:.1} GB free in {shown}. Some games need room for saves and shader caches.",
                free as f64 / 1_073_741_824.0
            ),
        ));
    }
}

fn emulator_checks(rom: &Value, out: &mut Vec<Value>) {
    let mapping = &rom["mapping"];
    let slug = [
        text(rom, "platform_fs_slug"),
        text(rom, "platform_slug"),
        text(mapping, "platform"),
    ];
    let slug = slug.into_iter().find(|slug| !slug.is_empty());
    let (platform_page, emulators_page) = match &slug {
        Some(slug) => (
            format!("/platform/{}", quote_segment(slug)),
            format!("/emulators?platform={}", quote_segment(slug)),
        ),
        None => ("/platforms".into(), "/emulators".into()),
    };
    let on_platform = |check| with_fix(check, "Open platform", &platform_page);
    let launcher = text(mapping, "launcher");
    let first = |names: [String; 2], other: &str| {
        let mut names = names.into_iter().filter(|name| !name.is_empty());
        names.next().unwrap_or_else(|| other.to_string())
    };
    let name = first(
        [text(mapping, "launcher_name"), launcher.clone()],
        "The emulator",
    );
    let platform = first(
        [text(rom, "platform_name"), slug.unwrap_or_default()],
        "this platform",
    );
    if mapping["enabled"] == false {
        let note = check(
            "warn",
            "Emulation is off",
            "Turn emulation on from the Emulators page, then press Play again.",
        );
        out.push(with_fix(note, "Open Emulators", "/emulators"));
        return;
    }
    if launcher.is_empty() {
        out.push(on_platform(check(
            "bad",
            "No emulator is mapped for this platform",
            "Open the platform and choose an emulator, then press Play again.",
        )));
        return;
    }
    if mapping["launcher_ready"] == false {
        let note = check(
            "bad",
            format!("{name} is not installed"),
            format!("Install {name} from the Emulators page, then press Play again."),
        );
        out.push(with_fix(note, "Open Emulators", &emulators_page));
    } else {
        let path = text(mapping, "launcher_path");
        out.push(check("ok", format!("{name} is installed"), path));
    }
    if mapping["core_ready"] == false {
        let missing = names(mapping, "core_missing").join(", ");
        let detail = if missing.is_empty() {
            "This platform needs a libretro core before it can start.".to_string()
        } else {
            format!("Missing {missing}. Install the core from the platform page.")
        };
        let title = format!("{name} has no {platform} core installed");
        out.push(on_platform(check("bad", title, detail)));
    } else if !text(mapping, "core").is_empty() || mapping["core_required"] == true {
        out.push(check("ok", "Its core is installed", text(mapping, "core")));
    }
    let mut needs = |missing: &str, folder: &str, what: &str| {
        let missing = names(mapping, missing).join(", ");
        let folder = text(mapping, folder);
        if missing.is_empty() {
            return false;
        }
        let place = if folder.is_empty() {
            String::new()
        } else {
            format!(" in {folder}")
        };
        out.push(on_platform(check(
            "bad",
            format!("{name} needs {what}"),
            format!("Missing {missing}{place}. Install them from the platform page."),
        )));
        true
    };
    let no_bios = needs("bios_missing", "bios_folder", "BIOS files");
    needs("storage_missing", "storage_folder", "extra storage files");
    if !no_bios && !names(mapping, "bios_required").is_empty() {
        let folder = text(mapping, "bios_folder");
        out.push(check("ok", "BIOS files are in place", folder));
    }
}

/// Every check for one game: problems first, what it printed last.
pub fn collect(rom: &Value, log: &Path) -> Vec<Value> {
    let installed = rom["installed"]
        .as_object()
        .is_some_and(|row| !row.is_empty());
    let mut path = text(&rom["installed"], "path");
    if path.is_empty() {
        path = text(rom, "target");
    }
    if !installed && path.is_empty() {
        return vec![check(
            "bad",
            "The game isn't installed on this machine",
            "Install it first, then press Play. Troubleshoot can check the game once it is \
             installed.",
        )];
    }
    let mut out = Vec::new();
    file_checks(&path, &mut out);
    emulator_checks(rom, &mut out);
    let file = Path::new(&path).file_name().unwrap_or_default();
    let needles = [
        path.clone(),
        file.to_string_lossy().into_owned(),
        text(rom, "target"),
        text(rom, "file_name"),
    ];
    let lines = last_output(log, &needles);
    out.extend(complaint(&lines));
    let order = ["bad", "warn", "info", "ok"];
    out.sort_by_key(|row| order.iter().position(|level| row["level"] == *level));
    if !lines.is_empty() {
        let mut last = check("info", "What it printed last time", lines.join("\n"));
        last["log"] = json!(true);
        out.push(last);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn titles(rows: &[Value]) -> Vec<String> {
        rows.iter().map(|row| text(row, "title")).collect()
    }

    #[test]
    fn problems_come_first_and_the_last_launch_of_this_game_is_shown() {
        let dir = std::env::temp_dir().join(format!("rommarcade-why-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&dir).unwrap();
        let (game, log) = (dir.join("Game.iso"), dir.join("launcher.log"));
        std::fs::write(&game, "x").unwrap();
        std::fs::write(
            &log,
            "\n--- 2026-12-19 10:00:00 rommarcade: emu Game.iso\nold\n\
             \n--- 2026-12-19 11:00:00 rommarcade: emu Game.iso\n--- not a launch\n\
             libfoo.so: cannot open shared object file\n\
             \n--- 2026-12-19 12:00:00 rommarcade: emu Other.iso\nfine\n",
        )
        .unwrap();
        let rom = json!({
            "installed": {"path": game}, "platform_fs_slug": "a b", "platform_name": "Saturn",
            "mapping": {"launcher": "emu", "launcher_name": "Emu", "core_ready": false,
                        "core_missing": ["x_libretro"], "bios_missing": ["b.bin"],
                        "bios_folder": "/bios", "bios_required": ["b.bin"]},
        });
        let rows = collect(&rom, &log);
        assert_eq!(
            titles(&rows)[..3],
            [
                "Emu has no Saturn core installed",
                "Emu needs BIOS files",
                "It says something it needs is missing"
            ]
        );
        assert_eq!(rows[1]["fix"]["to"], "/platform/a%20b");
        assert_eq!(
            rows[1]["detail"],
            "Missing b.bin in /bios. Install them from the platform page."
        );
        let last = rows.last().unwrap();
        assert_eq!(last["log"], true);
        assert_eq!(
            last["detail"],
            "--- not a launch\nlibfoo.so: cannot open shared object file"
        );
        assert!(!dir.join(".rommarcade-write-test").exists());
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn a_game_that_is_gone_or_was_never_here_is_said_so() {
        let log = Path::new("/nonexistent/log");
        let rows = collect(&json!({"mapping": {}}), log);
        assert_eq!(titles(&rows), ["The game isn't installed on this machine"]);
        let rom = json!({"installed": {"path": "/nonexistent/g"}, "mapping": {"enabled": false}});
        assert_eq!(
            titles(&collect(&rom, log)),
            ["Its game files aren't there anymore", "Emulation is off"]
        );
    }
}
