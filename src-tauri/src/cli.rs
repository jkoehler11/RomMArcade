//! What `rommarcade` does from a terminal, before any window.

use serde_json::{json, Value};

use crate::commands::core::CoreState;
use crate::commands::status::status_from;
use crate::domain::config::ConfigStore;
use crate::domain::deeplink::parse_deeplink;
use crate::domain::lock;
use crate::domain::paths::{config_dir, data_dir};

const USAGE: &str = "\
Usage: rommarcade [command]

  app                    open RomMArcade (the default)
  bigpicture             open in Big Picture, full screen, this time
  kiosk [--platform a,b] open the cabinet full screen, locked until the PIN
  open <url>             open a rommarcade:// link
  status                 print the server, emulators and updates
  where                  print the config and data folders
  version                print the version

--bigpicture and --kiosk do the same as the commands. On a machine that is not
set up yet, both open the setup full screen first.";

/// What the window should open as.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Opens {
    Window,
    BigPicture,
    Cabinet,
}

/// What a command line asks for.
#[derive(Debug, PartialEq, Eq)]
pub enum Action {
    Window,
    BigPicture,
    Cabinet(Vec<String>),
    Open(String),
    Status,
    Where,
    Version,
    Help,
    Unknown(String),
}

/// `args` without the program's own name.  Flags the desktop or an AppImage
/// adds still open the window.
pub fn parse(args: &[String]) -> Action {
    if args.iter().any(|arg| arg == "--version") {
        return Action::Version;
    }
    if args.iter().any(|arg| arg == "--help" || arg == "-h") {
        return Action::Help;
    }
    let has = |flags: &[&str]| args.iter().any(|arg| flags.contains(&arg.as_str()));
    let mut rest = args.iter();
    let first = rest.next().map(String::as_str);
    // Asked for both, the machine is locked: the stricter of the two.
    if first == Some("kiosk") || has(&["--kiosk"]) {
        return Action::Cabinet(platforms_of(args));
    }
    if has(&["--bigpicture", "--big-picture"]) {
        return Action::BigPicture;
    }
    match first {
        None | Some("app" | "desktop") => Action::Window,
        Some("bigpicture" | "big-picture") => Action::BigPicture,
        Some("open") => Action::Open(rest.next().cloned().unwrap_or_default()),
        Some("status") => Action::Status,
        Some("where") => Action::Where,
        Some("version") => Action::Version,
        Some("help") => Action::Help,
        Some(other) if other.starts_with('-') || other.contains("://") => Action::Window,
        Some(other) => Action::Unknown(other.to_string()),
    }
}

/// The platforms after `--platform`.
fn platforms_of(args: &[String]) -> Vec<String> {
    let mut platforms = String::new();
    let mut rest = args.iter();
    while let Some(arg) = rest.next() {
        if arg == "--platform" {
            platforms = rest.next().cloned().unwrap_or_default();
        } else if let Some(value) = arg.strip_prefix("--platform=") {
            platforms = value.to_string();
        }
    }
    let slugs = platforms.split(',').map(|slug| slug.trim().to_lowercase());
    slugs.filter(|slug| !slug.is_empty()).collect()
}

/// Run what needs no window.  `Err` carries what the window should open as.
pub fn run(action: Action) -> Result<i32, Opens> {
    match action {
        Action::Window => return Err(Opens::Window),
        Action::BigPicture => return Err(Opens::BigPicture),
        Action::Cabinet(platforms) => {
            force_cabinet(&ConfigStore::new(None), &platforms);
            return Err(Opens::Cabinet);
        }
        Action::Open(url) => return Ok(open(&url)),
        Action::Status => {
            let shell = json!({"registered": false, "error": null});
            for line in lines(&status_from(&CoreState::new(), false, json!({}), shell)) {
                println!("{line}");
            }
        }
        Action::Where => {
            println!("config: {}", config_dir().display());
            println!("data:   {}", data_dir().display());
        }
        Action::Version => println!("{}", crate::version_line(env!("ROMMARCADE_BUILD"))),
        Action::Help => println!("{USAGE}"),
        Action::Unknown(name) => {
            eprintln!("rommarcade: there is no command \"{name}\".\n\n{USAGE}");
            return Ok(2);
        }
    }
    Ok(0)
}

/// Lock this run of the app, whatever the settings say.
pub fn force_cabinet(config: &ConfigStore, platforms: &[String]) {
    lock::force();
    if !platforms.is_empty() {
        // Whoever has the terminal owns the machine, so the choice is kept.
        match config.update(&json!({"lock": {"platforms": platforms}})) {
            Ok(_) => println!("RomMArcade: kiosk shows {}", platforms.join(", ")),
            Err(error) => eprintln!("RomMArcade: {}", error.0),
        }
    }
    let pin = config.get()["lock"]["pin_hash"].clone();
    if pin.as_str().is_none_or(str::is_empty) {
        eprintln!(
            "RomMArcade: no kiosk PIN is set yet. Set one in Settings, Kiosk, before\n\
             leaving this machine unattended; without it the mode is not a lock."
        );
    }
}

/// Start the app on a link; a running one takes it over.
fn open(url: &str) -> i32 {
    if let Err(error) = parse_deeplink(url) {
        eprintln!("RomMArcade: {error}");
        return 2;
    }
    let Ok(program) = std::env::current_exe() else {
        return 1;
    };
    let mut command = std::process::Command::new(program);
    command.arg(url);
    // Replacing this process keeps an AppImage's files mounted.
    #[cfg(unix)]
    let error = {
        use std::os::unix::process::CommandExt;
        Some(command.exec())
    };
    #[cfg(not(unix))]
    let error = command.spawn().err();
    match error {
        Some(error) => {
            eprintln!("RomMArcade: {error}");
            1
        }
        None => 0,
    }
}

fn lines(status: &Value) -> Vec<String> {
    let text = |value: &Value| value.as_str().unwrap_or_default().to_string();
    let mut out = vec![format!("RomMArcade {}", text(&status["version"]))];
    let server = &status["server"];
    if server["configured"] == true {
        let reached = match server["reachable"] == true {
            true => "reachable",
            false => "unreachable",
        };
        let version = text(&server["version"]);
        let version = if version.is_empty() {
            "unknown version".to_string()
        } else {
            version
        };
        let url = text(&server["url"]);
        out.push(format!("Server: {url} ({reached}, {version})"));
        if server["user"].is_object() {
            let (name, role) = (&server["user"]["username"], &server["user"]["role"]);
            out.push(format!("User:   {} ({})", text(name), text(role)));
        }
    } else {
        out.push("Server: not configured yet".to_string());
    }
    let emulation = &status["emulation"];
    let mut detail = text(&emulation["reason"]);
    if detail.is_empty() && emulation["emulibrary"]["available"] == true {
        detail = format!("EmuLibrary {}", text(&emulation["emulibrary"]["version"]));
    }
    let mut line = format!("Emulators: {}", text(&emulation["provider"]));
    if !detail.is_empty() {
        line.push_str(&format!(" — {detail}"));
    }
    out.push(line);
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn asked(line: &str) -> Action {
        let args: Vec<String> = line.split_whitespace().map(String::from).collect();
        parse(&args)
    }

    #[test]
    fn a_command_line_says_what_to_do() {
        for window in ["", "app", "rommarcade://rom/1", "--no-sandbox"] {
            assert_eq!(asked(window), Action::Window, "{window}");
        }
        let shown = Action::Cabinet(vec!["nes".to_string(), "snes".to_string()]);
        assert_eq!(asked("kiosk --platform NES,snes,"), shown);
        assert_eq!(asked("kiosk --platform=nes,snes"), shown);
        assert_eq!(asked("kiosk"), Action::Cabinet(Vec::new()));
        for line in [
            "bigpicture",
            "big-picture",
            "--bigpicture",
            "--big-picture",
            "app --bigpicture",
        ] {
            assert_eq!(asked(line), Action::BigPicture, "{line}");
        }
        assert_eq!(asked("--kiosk"), Action::Cabinet(Vec::new()));
        assert_eq!(asked("--kiosk --platform nes,snes"), shown);
        assert_eq!(asked("--bigpicture --kiosk"), Action::Cabinet(Vec::new()));
        assert_eq!(asked("--bigpicture --version"), Action::Version);
        assert_eq!(
            asked("open rommarcade://rom/1"),
            Action::Open("rommarcade://rom/1".into())
        );
        assert_eq!(asked("app --version"), Action::Version);
        assert_eq!(asked("serve"), Action::Unknown("serve".into()));
    }

    #[test]
    fn the_status_reads_as_lines() {
        let status = json!({
            "version": "1.0",
            "server": {"configured": true, "reachable": false, "url": "http://romm"},
            "emulation": {"provider": "emulibrary",
                "emulibrary": {"available": true, "version": "1.8.1"}},
        });
        assert_eq!(
            lines(&status),
            [
                "RomMArcade 1.0",
                "Server: http://romm (unreachable, unknown version)",
                "Emulators: emulibrary — EmuLibrary 1.8.1",
            ]
        );
        assert_eq!(lines(&json!({}))[1], "Server: not configured yet");
    }
}
