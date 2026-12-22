//! How a launch reaches the screen: fullscreen flags, one set per emulator.
//!
//! Every flag was read off that emulator's own `--help`.  An emulator missing
//! from the table has no flag we trust, so it keeps its own window mode and the
//! settings page says so.  Also which display, and starting the program itself.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::process::{Child, Stdio};

use serde_json::{json, Value};

use super::config::truthy;
use super::program;

const FULLSCREEN_FLAGS: &[(&str, &[&str])] = &[
    ("retroarch", &["--fullscreen"]),
    ("duckstation", &["-fullscreen"]),
    // Dolphin has no fullscreen switch, only config overrides.
    ("dolphin", &["-C", "Dolphin.Display.Fullscreen=True"]),
    ("primehack", &["-C", "Dolphin.Display.Fullscreen=True"]),
    ("cemu", &["-f"]),
    ("azahar", &["-f"]),
    ("citra", &["-f"]),
    ("xemu", &["-full-screen"]),
    ("ryujinx", &["--fullscreen"]),
    ("eden", &["-f"]),
    ("ppsspp", &["--fullscreen"]),
    ("pcsx2", &["-fullscreen"]),
    ("flycast", &["-config", "video:fullscreen=yes"]),
];

/// `/path/to/DuckStation.AppImage`, `duck_station` and `duckstation` agree.
pub fn normalise(emulator: &str) -> String {
    let name = emulator.trim().to_lowercase();
    let mut name = name.rsplit(['/', '\\']).next().unwrap_or("");
    for suffix in [".appimage", ".sh", ".bat", ".cmd", ".exe"] {
        if let Some(stem) = name.strip_suffix(suffix) {
            name = stem;
            break;
        }
    }
    name.replace('_', "-")
}

/// The flags that emulator understands; none when it is unknown.
pub fn flags_for(emulator: &str) -> &'static [&'static str] {
    let name = normalise(emulator);
    let exact = FULLSCREEN_FLAGS.iter().find(|(key, _)| *key == name);
    exact
        .or_else(|| {
            FULLSCREEN_FLAGS.iter().find(|(key, _)| {
                name.strip_prefix(key)
                    .is_some_and(|rest| rest.starts_with('-'))
                    || name
                        .strip_suffix(key)
                        .is_some_and(|rest| rest.ends_with('-'))
            })
        })
        .map_or(&[], |(_, flags)| flags)
}

/// The per-emulator switch: absent means on, because a cabinet asked for a game.
pub fn fullscreen_enabled(table: &Value, emulator: &str) -> bool {
    let name = emulator.trim().to_lowercase();
    let switch = table.get(&name).or_else(|| table.get(normalise(&name)));
    switch.is_none_or(truthy)
}

/// Where an emulator's own arguments start: after the program, or after the
/// app id for `flatpak run <id>`, which reads everything before it itself.
fn arguments_start(command: &[String]) -> usize {
    let program = Path::new(&command[0]).file_name().unwrap_or_default();
    if !program.eq_ignore_ascii_case("flatpak") {
        return 1;
    }
    let Some(run) = command.iter().position(|part| part == "run") else {
        return 1;
    };
    let mut rest = command.iter().enumerate().skip(run + 1);
    rest.find(|(_, part)| !part.starts_with('-'))
        .map_or(1, |(at, _)| at + 1)
}

pub fn apply_fullscreen(command: &mut Vec<String>, emulator: &str) {
    let flags = flags_for(emulator);
    if !command.is_empty() && !command.iter().any(|part| flags.contains(&part.as_str())) {
        let at = arguments_start(command);
        command.splice(at..at, flags.iter().map(|flag| flag.to_string()));
    }
}

/// Advice for a launch that died, when its output says why.  MAME's split sets
/// are the case: it names files that are in the parent set.
pub fn failure_hint(emulator: &str, output: &str) -> &'static str {
    let missing = output.to_lowercase().contains("not found");
    if missing && matches!(normalise(emulator).as_str(), "mame" | "arcade") {
        return "That is a split MAME set without its parent: install the parent archive for \
                this game, or a merged set, and it will start.";
    }
    ""
}

/// Ryujinx has no monitor switch: it opens where its settings say and goes
/// fullscreen on that screen.
fn place_ryujinx(display: &Value, config_root: &Path) -> Option<PathBuf> {
    let (x, y) = (display["x"].as_i64()?, display["y"].as_i64()?);
    let path = config_root.join("Ryujinx").join("Config.json");
    let mut config: Value = serde_json::from_slice(&std::fs::read(&path).ok()?).ok()?;
    let startup = config.as_object_mut()?.entry("window_startup");
    let startup = startup.or_insert_with(|| json!({}));
    if !startup.is_object() {
        *startup = json!({});
    }
    for (size, at, screen, origin, least, usual) in [
        (
            "window_size_width",
            "window_position_x",
            "width",
            x,
            320,
            1280,
        ),
        (
            "window_size_height",
            "window_position_y",
            "height",
            y,
            200,
            720,
        ),
    ] {
        let screen = display[screen].as_i64().unwrap_or(0);
        let kept = startup[size].as_i64().filter(|size| *size != 0);
        let mut wide = kept.unwrap_or(usual).max(least);
        if screen > 0 {
            wide = wide.min(screen);
        }
        startup[size] = json!(wide);
        // Centred, so the whole window is on that screen.
        startup[at] = json!(origin + ((screen - wide) / 2).max(0));
    }
    let text = serde_json::to_string_pretty(&config).ok()? + "\n";
    super::saves::write_atomic(&path, text.as_bytes()).ok()?;
    Some(path)
}

/// Ask for one display.  RetroArch takes a number from an extra config file,
/// counted from one because zero is "any" to it.  SDL programs read theirs from the environment, and the desktop has the last
/// word.  `write` is off for a dry run.
pub fn apply_display(
    command: &mut Vec<String>,
    env: &mut BTreeMap<String, String>,
    display: &Value,
    emulator: &str,
    data_dir: &Path,
    write: bool,
) {
    let index = display["index"].as_i64().unwrap_or(0);
    env.insert("SDL_VIDEO_FULLSCREEN_DISPLAY".into(), index.to_string());
    if let (Some(x), Some(y)) = (display["x"].as_i64(), display["y"].as_i64()) {
        env.insert("SDL_VIDEO_WINDOW_POS".into(), format!("{x},{y}"));
    }
    let name = normalise(emulator);
    if write && name.split('-').any(|part| part == "ryujinx") {
        let root = std::env::var("XDG_CONFIG_HOME").ok();
        let root = root.filter(|root| !root.is_empty()).map(PathBuf::from);
        place_ryujinx(
            display,
            &root.unwrap_or_else(|| super::paths::home_dir().join(".config")),
        );
    }
    if name != "retroarch" {
        return;
    }
    let file = data_dir.join("launch-display.cfg");
    let monitor = display["x11_index"].as_i64().unwrap_or(index) + 1;
    let line = format!("video_monitor_index = \"{monitor}\"\n");
    if write && super::saves::write_atomic(&file, line.as_bytes()).is_err() {
        return;
    }
    if !command
        .iter()
        .any(|part| part.starts_with("--appendconfig"))
    {
        command.push(format!("--appendconfig={}", file.display()));
    }
}

/// What a program started from a service lacks to open a window here.
#[cfg(target_os = "linux")]
fn session_env(has: &dyn Fn(&str) -> bool) -> Vec<(&'static str, String)> {
    // SAFETY: getuid has no failure and no arguments.
    let runtime = std::env::var("XDG_RUNTIME_DIR")
        .ok()
        .filter(|dir| !dir.is_empty())
        .unwrap_or_else(|| format!("/run/user/{}", unsafe { libc::getuid() }));
    let first = |prefix: &str| {
        let entries = std::fs::read_dir(&runtime).into_iter().flatten().flatten();
        let names = entries.map(|entry| entry.file_name().to_string_lossy().into_owned());
        names
            .filter(|name| name.starts_with(prefix) && !name.ends_with(".lock"))
            .min()
    };
    let mut out = Vec::new();
    if !has("WAYLAND_DISPLAY") {
        out.extend(first("wayland-").map(|name| ("WAYLAND_DISPLAY", name)));
    }
    if !has("XAUTHORITY") {
        out.extend(first("xauth_").map(|name| ("XAUTHORITY", format!("{runtime}/{name}"))));
    }
    if !has("DISPLAY") {
        out.push(("DISPLAY", ":0".into()));
    }
    out.push(("XDG_RUNTIME_DIR", runtime));
    let local = super::paths::home_dir().join(".local/bin");
    let path = std::env::var("PATH").unwrap_or_default();
    out.push(("PATH", format!("{path}:{}", local.display())));
    out
}

/// The wall clock, as the launch log writes it.
fn local_time() -> String {
    #[cfg(unix)]
    let [year, month, day, hour, minute, second] = {
        // SAFETY: both are plain C structs, and localtime_r fills in `parts`.
        let parts = unsafe {
            let now = libc::time(std::ptr::null_mut());
            let mut parts: libc::tm = std::mem::zeroed();
            libc::localtime_r(&now, &mut parts);
            parts
        };
        [
            parts.tm_year + 1900,
            parts.tm_mon + 1,
            parts.tm_mday,
            parts.tm_hour,
            parts.tm_min,
            parts.tm_sec,
        ]
    };
    #[cfg(windows)]
    let [year, month, day, hour, minute, second] = {
        #[link(name = "kernel32")]
        extern "system" {
            // Year, month, day of the week, day, hour, minute, second, millisecond.
            fn GetLocalTime(time: *mut [u16; 8]);
        }
        let mut time = [0_u16; 8];
        // SAFETY: SYSTEMTIME is eight 16-bit numbers.
        unsafe { GetLocalTime(&mut time) };
        [time[0], time[1], time[3], time[4], time[5], time[6]]
    };
    format!("{year:04}-{month:02}-{day:02} {hour:02}:{minute:02}:{second:02}")
}

/// Whether a program is there: a path, or a name on the search path.
pub fn exists(name: &str) -> bool {
    let extra = super::paths::home_dir().join(".local/bin");
    Path::new(name).exists()
        || super::highscores::which(name).is_some()
        || extra.join(name).is_file()
}

/// Start an emulator that outlives this app, its output in the launch log.
pub fn spawn(
    argv: &[String],
    env: &BTreeMap<String, String>,
    cwd: &str,
    log: &Path,
) -> std::io::Result<Child> {
    use std::io::Write;
    if let Some(folder) = log.parent() {
        std::fs::create_dir_all(folder)?;
    }
    let mut output = std::fs::File::options()
        .create(true)
        .append(true)
        .open(log)?;
    let stamp = local_time();
    writeln!(output, "\n--- {stamp} rommarcade: {}", argv.join(" "))?;
    let mut command = program::command(&argv[0]);
    #[cfg(target_os = "linux")]
    {
        let has = |name: &str| std::env::var(name).is_ok_and(|value| !value.is_empty());
        command.envs(session_env(&has));
        // Azahar's AppImage has no Wayland plugin and crashes when told to use it.
        if argv.iter().any(|part| {
            let name = Path::new(part).file_name().unwrap_or_default();
            name.to_string_lossy().to_lowercase().contains("azahar")
        }) {
            command.env("QT_QPA_PLATFORM", "xcb");
        }
    }
    command
        .args(&argv[1..])
        .envs(env)
        .stdin(Stdio::null())
        .stdout(output.try_clone()?)
        .stderr(output);
    if !cwd.is_empty() {
        // A portable emulator's own folder, not made before its first use.
        std::fs::create_dir_all(cwd)?;
        command.current_dir(cwd);
    }
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        // SAFETY: setsid is safe to call between fork and exec.
        unsafe {
            command.pre_exec(|| {
                libc::setsid();
                Ok(())
            });
        }
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0000_0208); // DETACHED_PROCESS, its own group
    }
    command.spawn()
}

/// Ask the emulator and what it started to end, or make them.  The caller
/// holds the child unreaped, so its id cannot be another program's.
pub fn end(child: &mut Child, force: bool) {
    #[cfg(unix)]
    {
        let pid = child.id() as i32;
        let signal = if force { libc::SIGKILL } else { libc::SIGTERM };
        // SAFETY: plain calls; `spawn` made the child lead its own group.
        unsafe {
            if libc::getpgid(pid) == pid {
                libc::killpg(pid, signal);
                return;
            }
        }
        if !force {
            // SAFETY: as above.
            unsafe { libc::kill(pid, signal) };
            return;
        }
    }
    let _ = force;
    let _ = child.kill();
}

/// The three answers Dolphin's first run and an NKit disc image would stop to
/// ask about.  On Android the app writes them into Dolphin's own Dolphin.ini
/// through its DocumentsProvider; desktop passes the same values as flags.
pub fn merge_dolphin_first_run(text: &str) -> String {
    let sections: [(&str, &[(&str, &str)]); 2] = [
        ("Interface", &[("SkipNKitWarning", "True")]),
        (
            "Analytics",
            &[("Enabled", "False"), ("PermissionAsked", "True")],
        ),
    ];
    merge_ini(text, &sections)
}

/// Set `section/key = value` in an INI file, keeping every other line and
/// section in place.  A missing section or key is added once.
fn merge_ini(text: &str, sections: &[(&str, &[(&str, &str)])]) -> String {
    let newline = if text.contains("\r\n") { "\r\n" } else { "\n" };
    let body = text.trim_end_matches(['\r', '\n']);
    let mut lines: Vec<String> = if body.is_empty() {
        Vec::new()
    } else {
        body.split('\n')
            .map(|line| line.trim_end_matches('\r').to_string())
            .collect()
    };
    for (section, entries) in sections {
        let header = format!("[{section}]");
        let start = if let Some(at) = lines
            .iter()
            .position(|line| line.trim().eq_ignore_ascii_case(&header))
        {
            at
        } else {
            if !lines.is_empty() && !lines.last().is_some_and(|line| line.trim().is_empty()) {
                lines.push(String::new());
            }
            lines.push(header);
            lines.len() - 1
        };
        let end = (start + 1..lines.len())
            .find(|&at| {
                let line = lines[at].trim();
                line.starts_with('[') && line.ends_with(']')
            })
            .unwrap_or(lines.len());
        let mut tail = end;
        while tail > start + 1 && lines[tail - 1].trim().is_empty() {
            tail -= 1;
        }
        for (key, value) in *entries {
            let wanted = format!("{key} = {value}");
            let found = (start + 1..tail).find(|&at| {
                lines[at]
                    .trim()
                    .split_once('=')
                    .is_some_and(|(name, _)| name.trim().eq_ignore_ascii_case(key))
            });
            match found {
                Some(at) => {
                    if lines[at] != wanted {
                        lines[at] = wanted;
                    }
                }
                None => {
                    lines.insert(tail, wanted);
                    tail += 1;
                }
            }
        }
    }
    let mut out = lines.join(newline);
    if !out.is_empty() {
        out.push_str(newline);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn first_run_settings_fill_an_empty_dolphin_ini() {
        assert_eq!(
            merge_dolphin_first_run(""),
            "[Interface]\nSkipNKitWarning = True\n\n[Analytics]\nEnabled = False\nPermissionAsked = True\n"
        );
    }

    #[test]
    fn first_run_settings_keep_the_rest_of_dolphin_ini() {
        let before = "[Core]\nFastDiscSpeed = True\n\n[Interface]\nLanguage = 0\nSkipNKitWarning = False\n\n[Analytics]\nEnabled = True\nPermissionAsked = False\n";
        let after = "[Core]\nFastDiscSpeed = True\n\n[Interface]\nLanguage = 0\nSkipNKitWarning = True\n\n[Analytics]\nEnabled = False\nPermissionAsked = True\n";
        assert_eq!(merge_dolphin_first_run(before), after);
        assert_eq!(merge_dolphin_first_run(after), after);
    }

    #[test]
    fn first_run_settings_keep_crlf_ini_file_style() {
        let before = "[Interface]\r\nLanguage = 0\r\n";
        let after = "[Interface]\r\nLanguage = 0\r\nSkipNKitWarning = True\r\n\r\n[Analytics]\r\nEnabled = False\r\nPermissionAsked = True\r\n";
        assert_eq!(merge_dolphin_first_run(before), after);
    }

    #[test]
    fn an_emulator_is_known_by_its_id_its_file_or_a_fork_of_it() {
        assert_eq!(flags_for("/apps/DuckStation.AppImage"), ["-fullscreen"]);
        assert_eq!(flags_for("xemu-emu"), ["-full-screen"]);
        assert_eq!(flags_for("dolphin_emu"), flags_for("dolphin"));
        assert!(flags_for("mame").is_empty());
        assert!(flags_for("").is_empty());
    }

    fn argv(parts: &str) -> Vec<String> {
        parts.split(' ').map(String::from).collect()
    }

    #[test]
    fn the_flag_goes_where_the_emulator_reads_it() {
        let with = |parts: &str, emulator: &str| {
            let mut command = argv(parts);
            apply_fullscreen(&mut command, emulator);
            command.join(" ")
        };
        assert_eq!(
            with(
                "flatpak run --user org.libretro.RetroArch -L a b",
                "retroarch"
            ),
            "flatpak run --user org.libretro.RetroArch --fullscreen -L a b"
        );
        assert_eq!(
            with("/a/xemu -dvd_path g", "xemu"),
            "/a/xemu -full-screen -dvd_path g"
        );
        assert_eq!(with("/a/cemu -f -g x", "cemu"), "/a/cemu -f -g x");
        assert_eq!(with("/a/odd x", "odd"), "/a/odd x");
        let table = json!({"retroarch": false, "duckstation": true});
        assert!(!fullscreen_enabled(&table, "RetroArch"));
        assert!(fullscreen_enabled(&table, "mgba") && fullscreen_enabled(&Value::Null, "x"));
    }

    #[test]
    fn a_display_is_asked_for_in_each_emulators_way() {
        let dir = std::env::temp_dir().join(format!("rommarcade-display-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(dir.join("Ryujinx")).unwrap();
        let file = dir.join("Ryujinx/Config.json");
        std::fs::write(
            &file,
            r#"{"version": 70, "window_startup": {"window_size_width": 4000}}"#,
        )
        .unwrap();
        let display = json!({"index": 1, "x": 1920, "y": 0, "width": 2560, "height": 1440});
        place_ryujinx(&display, &dir).unwrap();
        let config: Value = serde_json::from_slice(&std::fs::read(&file).unwrap()).unwrap();
        assert_eq!(config["version"], 70);
        assert_eq!(
            config["window_startup"],
            json!({"window_size_width": 2560, "window_size_height": 720,
                   "window_position_x": 1920, "window_position_y": 360})
        );
        let (mut command, mut env) = (argv("retroarch -L c g"), BTreeMap::new());
        apply_display(&mut command, &mut env, &display, "retroarch", &dir, true);
        assert!(command[4].starts_with("--appendconfig="));
        assert_eq!(env["SDL_VIDEO_WINDOW_POS"], "1920,0");
        let written = std::fs::read_to_string(dir.join("launch-display.cfg")).unwrap();
        assert_eq!(written, "video_monitor_index = \"2\"\n");
        // X11 can list the same screens in another order.
        let mut display = display;
        display["x11_index"] = json!(0);
        apply_display(&mut command, &mut env, &display, "retroarch", &dir, true);
        let written = std::fs::read_to_string(dir.join("launch-display.cfg")).unwrap();
        assert_eq!(written, "video_monitor_index = \"1\"\n");
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[cfg(unix)]
    #[test]
    fn a_started_program_logs_and_ends_with_everything_it_started() {
        let dir = std::env::temp_dir().join(format!("rommarcade-spawn-{}", uuid::Uuid::new_v4()));
        let log = dir.join("launcher.log");
        let script = "echo $FROM in $(basename $PWD); sleep 60 & echo $! > pid; wait";
        let command = ["sh", "-c", script].map(String::from);
        let env = BTreeMap::from([("FROM".to_string(), "here".to_string())]);
        let cwd = dir.join("home").to_string_lossy().into_owned();
        let mut child = spawn(&command, &env, &cwd, &log).unwrap();
        let pid_file = dir.join("home/pid");
        let pid = loop {
            let text = std::fs::read_to_string(&pid_file).unwrap_or_default();
            if let Ok(pid) = text.trim().parse::<i32>() {
                break pid;
            }
            std::thread::sleep(std::time::Duration::from_millis(10));
        };
        end(&mut child, false);
        assert!(!child.wait().unwrap().success());
        // Gone, or waiting for its new parent to notice.
        let stat = || std::fs::read_to_string(format!("/proc/{pid}/stat")).unwrap_or_default();
        for _ in 0..100 {
            if !stat().contains(") S") {
                break;
            }
            std::thread::sleep(std::time::Duration::from_millis(10));
        }
        assert!(!stat().contains(") S"));
        let text = std::fs::read_to_string(&log).unwrap();
        assert!(text.contains(" rommarcade: sh -c ") && text.contains("here in home"));
        std::fs::remove_dir_all(dir).unwrap();
    }
}
