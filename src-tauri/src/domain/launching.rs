//! How a launch reaches the screen: fullscreen flags, one set per emulator.
//!
//! Every flag was read off that emulator's own `--help`.  An emulator missing
//! from the table has no flag we trust, so it keeps its own window mode and the
//! settings page says so.  Also which display, and starting the program itself.

use std::collections::BTreeMap;
use std::io::{Cursor, Read};
use std::path::{Path, PathBuf};
use std::process::{Child, Stdio};
use std::time::{Duration, Instant};

use serde_json::{json, Value};
use sha2::{Digest, Sha256};

use super::config::truthy;
use super::pad_bindings::section_values;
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
    ("flycast", &["-config", "window:fullscreen=yes"]),
    ("mgba", &["-f"]),
    ("melonds", &["-f"]),
    // RPCS3 reads the second only with the first.
    ("rpcs3", &["--no-gui", "--fullscreen"]),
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
    // As a whole: Dolphin's own command has other `-C` settings in it.
    let given = |part: &[String]| part.iter().eq(flags);
    if !command.is_empty() && !flags.is_empty() && !command.windows(flags.len()).any(given) {
        let at = arguments_start(command);
        command.splice(at..at, flags.iter().map(|flag| flag.to_string()));
    }
}

/// Whether this command runs a Flatpak, which has settings of its own.
pub fn is_sandboxed(command: &[String]) -> bool {
    let program = command.first().map(Path::new).and_then(Path::file_name);
    program.is_some_and(|name| name == "flatpak")
}

/// What an emulator asks for before it opens its first game, answered.  True
/// when something was written.
pub fn first_start(command: &[String], emulator: &str, home: &Path) -> std::io::Result<bool> {
    let sandboxed = is_sandboxed(command);
    match emulator {
        _ if cfg!(not(target_os = "linux")) => Ok(false),
        "cemu" => first_cemu(home, sandboxed),
        "xemu" => first_xemu(home, sandboxed, xbox_disk),
        _ => Ok(false),
    }
}

/// An empty Xbox hard drive, which the xemu project makes and gives away.  The
/// console stops at error 09 without one.
const XBOX_DISK: &str = "https://github.com/xemu-project/xemu-hdd-image/releases/download/1.0/\
                         xbox_hdd.qcow2.zip";
const XBOX_DISK_SHA256: &str = "d9f5a4c1224ff24cf9066067bda70cc8b9c874ea22b9c542eb2edbfc4621bb39";

fn xbox_disk() -> std::io::Result<Vec<u8>> {
    let client = super::tls::roots(reqwest::blocking::Client::builder())
        .timeout(Duration::from_secs(30))
        .user_agent(super::romm::USER_AGENT)
        .build();
    let zipped = client
        .and_then(|client| client.get(XBOX_DISK).send()?.error_for_status()?.bytes())
        .map_err(std::io::Error::other)?;
    if format!("{:x}", Sha256::digest(&zipped)) != XBOX_DISK_SHA256 {
        return Err(std::io::Error::other("not the file that was expected"));
    }
    let mut archive = zip::ZipArchive::new(Cursor::new(zipped))?;
    let mut disk = Vec::new();
    archive.by_name("xbox_hdd.qcow2")?.read_to_end(&mut disk)?;
    Ok(disk)
}

/// xemu opens its settings instead of the game until it knows the console's
/// two chips, which `bios.repair` puts in its data folder, and a hard drive.
fn first_xemu(
    home: &Path,
    sandboxed: bool,
    fetch_disk: impl Fn() -> std::io::Result<Vec<u8>>,
) -> std::io::Result<bool> {
    let data = home.join(match sandboxed {
        true => ".var/app/app.xemu.xemu/data/xemu",
        false => ".local/share/xemu",
    });
    let settings = data.join("xemu/xemu.toml");
    let text = std::fs::read_to_string(&settings).unwrap_or_default();
    let known = section_values(&text, "sys.files");
    let is_set = |key: &str| {
        let path = known.get(key).map(|path| path.trim_matches(['\'', '"']));
        path.is_some_and(|path| !path.is_empty())
    };
    let named = |is_it: &dyn Fn(&str) -> bool| {
        let files = std::fs::read_dir(&data).into_iter().flatten().flatten();
        let mut files: Vec<_> = files.map(|file| file.path()).collect();
        files.retain(|path| {
            let name = path.file_name().unwrap_or_default().to_string_lossy();
            path.is_file() && is_it(&name.to_lowercase())
        });
        files.into_iter().min()
    };
    let mut files = Vec::new();
    for (key, start) in [("bootrom_path", "mcpx"), ("flashrom_path", "complex")] {
        if !is_set(key) {
            let Some(chip) = named(&|name| name.starts_with(start)) else {
                return Ok(false);
            };
            files.push((key, chip));
        }
    }
    if !is_set("hdd_path") {
        let disk = match named(&|name| name.ends_with(".qcow2")) {
            Some(disk) => disk,
            None => {
                let disk = data.join("xbox_hdd.qcow2");
                super::saves::write_atomic(&disk, &fetch_disk()?)?;
                disk
            }
        };
        files.push(("hdd_path", disk));
    }
    let asks = !section_values(&text, "general").contains_key("show_welcome");
    if files.is_empty() && !asks {
        return Ok(false);
    }
    let mut rows = Vec::new();
    for (key, file) in files {
        let file = file.to_string_lossy();
        // A path in single quotes is taken as it is, so it cannot hold one.
        if file.contains('\'') {
            return Ok(false);
        }
        rows.push((key, format!("'{file}'")));
    }
    let rows: Vec<_> = rows.iter().map(|(key, file)| (*key, &file[..])).collect();
    let mut sections = vec![("sys.files", &rows[..])];
    if asks {
        sections.push(("general", &[("show_welcome", "false")]));
    }
    super::saves::write_atomic(&settings, merge_ini(&text, &sections).as_bytes())?;
    Ok(true)
}

/// Cemu's own first settings, but for the sound: see `linux_sound`.
const CEMU_SETTINGS: &str = "<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<content>
    <Graphic>
        <api>1</api>
    </Graphic>
    <Audio>
        <api>3</api>
        <TVVolume>50</TVVolume>
        <TVDevice>default</TVDevice>
    </Audio>
</content>
";

/// Cemu saves DirectSound as its sound system, on Linux too, and then hangs on
/// the game's splash (cemu-project/Cemu#2033).  Of its four, only the last
/// (Cubeb) exists here.
fn linux_sound(settings: &str) -> Option<String> {
    let (before, rest) = settings.split_once("<Audio>")?;
    let (audio, after) = rest.split_once("</Audio>")?;
    let (head, rest) = audio.split_once("<api>")?;
    let (api, tail) = rest.split_once("</api>")?;
    ["0", "1", "2"]
        .contains(&api.trim())
        .then(|| format!("{before}<Audio>{head}<api>3</api>{tail}</Audio>{after}"))
}

/// A new Cemu opens "Getting started" instead of the game.  It does so when it
/// has no settings file, and with one it needs the console's storage folder too.
fn first_cemu(home: &Path, sandboxed: bool) -> std::io::Result<bool> {
    let (config, data) = match sandboxed {
        true => (
            ".var/app/info.cemu.Cemu/config/Cemu",
            ".var/app/info.cemu.Cemu/data/Cemu",
        ),
        false => (".config/Cemu", ".local/share/Cemu"),
    };
    let settings = home.join(config).join("settings.xml");
    if settings.exists() {
        let Some(text) = linux_sound(&std::fs::read_to_string(&settings)?) else {
            return Ok(false);
        };
        super::saves::write_atomic(&settings, text.as_bytes())?;
        return Ok(true);
    }
    for folder in ["sys", "usr"] {
        std::fs::create_dir_all(home.join(data).join("mlc01").join(folder))?;
    }
    std::fs::create_dir_all(home.join(config))?;
    super::saves::write_atomic(&settings, CEMU_SETTINGS.as_bytes())?;
    Ok(true)
}

pub fn rpcs3_folder(home: &Path, sandboxed: bool) -> PathBuf {
    home.join(match sandboxed {
        true => ".var/app/net.rpcs3.RPCS3/config/rpcs3",
        false => ".config/rpcs3",
    })
}

/// The command that puts a PS3 system update into RPCS3 without a window, or
/// none when RPCS3 has the system files already.
fn firmware_command(command: &[String], update: &Path, home: &Path) -> Option<Vec<String>> {
    let sandboxed = is_sandboxed(command);
    if rpcs3_folder(home, sandboxed).join(PS3_VERSION).is_file() {
        return None;
    }
    let start = arguments_start(command);
    let mut out = command[..start].to_vec();
    if sandboxed {
        let folder = update.parent()?.to_string_lossy();
        // `flatpak run` takes its own options before the app's name.
        out.insert(start - 1, format!("--filesystem={folder}:ro"));
    }
    let update = update.to_string_lossy().into_owned();
    out.extend(["--headless".into(), "--installfw".into(), update]);
    Some(out)
}

/// The system's version, which every PS3 update has in it.
const PS3_VERSION: &str = "dev_flash/vsh/etc/version.txt";
const FIRMWARE_LIMIT: Duration = Duration::from_secs(180);

/// Give RPCS3 the PS3's system files, which it needs before any game and
/// otherwise takes from a menu only.  True when it installed them now.
pub fn install_ps3_firmware(
    command: &[String],
    env: &BTreeMap<String, String>,
    update: &Path,
    home: &Path,
    log: &Path,
) -> Result<bool, String> {
    let Some(install) = firmware_command(command, update, home) else {
        return Ok(false);
    };
    let folder = rpcs3_folder(home, is_sandboxed(command));
    let mut child = spawn(&install, env, "", log).map_err(|error| error.to_string())?;
    let leader = child.id();
    let until = Instant::now() + FIRMWARE_LIMIT;
    let (mut files, mut steady) = (0, 0);
    // In its Flatpak RPCS3 stays open afterwards, so the files say when it is
    // done: none has been added for three seconds.
    while Instant::now() < until && steady < 6 {
        if child.try_wait().ok().flatten().is_some() && !group_runs(leader) {
            break;
        }
        std::thread::sleep(Duration::from_millis(500));
        let now = count_files(&folder.join("dev_flash"));
        let complete = folder.join(PS3_VERSION).is_file() && now == files;
        steady = if complete { steady + 1 } else { 0 };
        files = now;
    }
    if group_runs(leader) {
        end_group(leader);
    }
    let _ = child.kill();
    let _ = child.wait();
    if folder.join(PS3_VERSION).is_file() {
        Ok(true)
    } else {
        Err(
            "RPCS3 did not install the PS3 system files. Check that PS3UPDAT.PUP is complete."
                .into(),
        )
    }
}

fn count_files(folder: &Path) -> usize {
    let entries = std::fs::read_dir(folder).into_iter().flatten().flatten();
    let count = |entry: std::fs::DirEntry| match entry.file_type() {
        Ok(kind) if kind.is_dir() => count_files(&entry.path()),
        _ => 1,
    };
    entries.map(count).sum()
}

/// Snes9x takes fullscreen from its settings file only.  The other settings and
/// their comments stay as they are; Snes9x fills in what a new file lacks.
pub fn fullscreen_setting(command: &[String], emulator: &str, home: &Path) -> Option<PathBuf> {
    if normalise(emulator) != "snes9x" || cfg!(not(target_os = "linux")) {
        return None;
    }
    let path = home.join(match is_sandboxed(command) {
        true => ".var/app/com.snes9x.Snes9x/config/snes9x/snes9x.conf",
        false => ".config/snes9x/snes9x.conf",
    });
    let text = std::fs::read_to_string(&path).unwrap_or_default();
    let on = |line: &str| {
        let (key, value) = line.split_once('=').unwrap_or_default();
        key.trim() == "FullscreenOnOpen" && value.trim().starts_with("true")
    };
    if text.lines().any(on) {
        return None;
    }
    let text = merge_ini(&text, &[("Display", &[("FullscreenOnOpen", "true")])]);
    std::fs::create_dir_all(path.parent()?).ok()?;
    super::saves::write_atomic(&path, text.as_bytes()).ok()?;
    Some(path)
}

/// What to say when a game did not start and its platform lacks BIOS files:
/// an emulator's exit code does not name them.
pub fn missing_bios(mapping: &Value) -> String {
    let names = mapping["bios_missing"].as_array().into_iter().flatten();
    let names: Vec<_> = names.filter_map(Value::as_str).collect();
    let [first, ..] = names.as_slice() else {
        return String::new();
    };
    let what = match names.len() {
        1 => first.to_string(),
        2 | 3 => names.join(", "),
        count => format!("{first} and {} more", count - 1),
    };
    format!("This platform's BIOS is missing: {what}. Add it from the platform's BIOS files.")
}

/// Advice for a launch that died, when its output says why.  MAME's split sets
/// are the case: it names files that are in the parent set.
pub fn failure_hint(emulator: &str, output: &str) -> &'static str {
    let missing = output.to_lowercase().contains("not found");
    if missing && matches!(normalise(emulator).as_str(), "mame" | "arcade") {
        return "This set lacks files that this MAME needs. It is from another MAME version, or \
                a split set without its parent archive.";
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

/// An added account's RetroArch saves, below its own folder.
pub fn own_saves(folder: &Path) -> PathBuf {
    folder.join("saves").join("retroarch")
}

pub fn own_states(folder: &Path) -> PathBuf {
    folder.join("states").join("retroarch")
}

/// Start RetroArch on an account's own folders, without a change to its
/// settings: what it is told here must not be saved over the first account's.
/// `write` is off for a dry run.
pub fn apply_own_folders(
    command: &mut Vec<String>,
    folder: &Path,
    write: bool,
) -> std::io::Result<()> {
    let (saves, states) = (own_saves(folder), own_states(folder));
    let file = folder.join("retroarch.cfg");
    if write {
        std::fs::create_dir_all(&saves)?;
        std::fs::create_dir_all(&states)?;
        let mut lines = String::new();
        for (key, path) in [
            ("savefile_directory", saves),
            ("savestate_directory", states),
        ] {
            lines += &format!("{key} = \"{}\"\n", path.display());
        }
        for key in [
            "savefiles_in_content_dir",
            "savestates_in_content_dir",
            "sort_savefiles_enable",
            "sort_savestates_enable",
            "sort_savefiles_by_content_enable",
            "sort_savestates_by_content_enable",
            "config_save_on_exit",
        ] {
            lines += &format!("{key} = \"false\"\n");
        }
        super::saves::write_atomic(&file, lines.as_bytes())?;
    }
    // It takes several files in one option.
    let given = command
        .iter_mut()
        .find(|part| part.starts_with("--appendconfig="));
    match given {
        Some(part) => *part += &format!("|{}", file.display()),
        None => command.push(format!("--appendconfig={}", file.display())),
    }
    Ok(())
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

/// Azahar's AppImage has no Wayland plugin and crashes when told to use it.
/// Its Flatpak has one, and is not let near X11 where there is Wayland.
#[cfg(target_os = "linux")]
fn needs_x11(argv: &[String]) -> bool {
    let name = |part: &String| {
        let name = Path::new(part).file_name().unwrap_or_default();
        name.to_string_lossy().to_lowercase()
    };
    argv.first()
        .is_some_and(|program| name(program) != "flatpak")
        && argv.iter().any(|part| name(part).contains("azahar"))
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
        if needs_x11(argv) {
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

/// Whether anything the child started still runs. `flatpak run` ends at a
/// signal while the emulator in its sandbox goes on, and may be asking whether
/// to quit; both are in the group that `spawn` made.
pub fn group_runs(leader: u32) -> bool {
    #[cfg(unix)]
    // SAFETY: a plain call; signal 0 only asks. The id stays taken while the
    // group has a member, so it is no other program's.
    return unsafe { libc::killpg(leader as i32, 0) == 0 };
    #[cfg(not(unix))]
    {
        let _ = leader;
        false
    }
}

/// Make what is left of the group end, once its leader has.
pub fn end_group(leader: u32) {
    #[cfg(unix)]
    // SAFETY: as in `group_runs`, which the caller has just asked.
    unsafe {
        libc::killpg(leader as i32, libc::SIGKILL);
    }
    #[cfg(not(unix))]
    let _ = leader;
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
pub(super) fn merge_ini(text: &str, sections: &[(&str, &[(&str, &str)])]) -> String {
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
    fn an_added_account_has_retroarch_on_its_own_folders() {
        let dir = std::env::temp_dir().join(format!("own-{}", uuid::Uuid::new_v4().simple()));
        let mut command = vec!["retroarch".to_string(), "--appendconfig=/d.cfg".to_string()];
        apply_own_folders(&mut command, &dir, false).unwrap();
        assert!(!dir.exists(), "a dry run writes nothing");
        assert_eq!(
            command[1],
            format!(
                "--appendconfig=/d.cfg|{}",
                dir.join("retroarch.cfg").display()
            )
        );
        let mut command = vec!["retroarch".to_string()];
        apply_own_folders(&mut command, &dir, true).unwrap();
        assert_eq!(command.len(), 2);
        let written = std::fs::read_to_string(dir.join("retroarch.cfg")).unwrap();
        let saves = own_saves(&dir);
        assert!(saves.is_dir() && own_states(&dir).is_dir());
        assert!(written.contains(&format!("savefile_directory = \"{}\"", saves.display())));
        // Else RetroArch writes these folders into the first account's settings.
        assert!(written.contains("config_save_on_exit = \"false\""));
        std::fs::remove_dir_all(dir).unwrap();
    }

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
        assert_eq!(flags_for("melonds"), ["-f"]);
        assert_eq!(flags_for("mgba"), ["-f"]);
        assert_eq!(flags_for("rpcs3"), ["--no-gui", "--fullscreen"]);
        assert!(flags_for("mame").is_empty());
        assert!(flags_for("").is_empty());
    }

    #[test]
    #[cfg(target_os = "linux")]
    fn snes9x_goes_fullscreen_by_its_settings_file() {
        let home = std::env::temp_dir().join(format!("rma-snes9x-{}", std::process::id()));
        let command = argv("/usr/bin/flatpak run com.snes9x.Snes9x a.sfc");
        let path = fullscreen_setting(&command, "snes9x", &home).unwrap();
        assert!(path.starts_with(home.join(".var/app/com.snes9x.Snes9x")));
        let text =
            "[Display]\nOSDSize = 24  # points\nFullscreenOnOpen        = false  # x\n\n[Files]\n";
        std::fs::write(&path, text).unwrap();
        assert!(fullscreen_setting(&command, "snes9x", &home).is_some());
        let after = std::fs::read_to_string(&path).unwrap();
        assert!(after.contains("OSDSize = 24  # points\nFullscreenOnOpen = true\n"));
        assert!(after.contains("[Files]"));
        assert_eq!(fullscreen_setting(&command, "snes9x", &home), None);
        assert_eq!(fullscreen_setting(&command, "mgba", &home), None);
        std::fs::remove_dir_all(home).unwrap();
    }

    #[test]
    #[cfg(target_os = "linux")]
    fn a_new_cemu_skips_getting_started() {
        let home = std::env::temp_dir().join(format!("rommarcade-cemu-{}", uuid::Uuid::new_v4()));
        let command = ["flatpak", "run", "info.cemu.Cemu"].map(String::from);
        let settings = home.join(".var/app/info.cemu.Cemu/config/Cemu/settings.xml");
        assert!(first_start(&command, "cemu", &home).unwrap());
        let text = std::fs::read_to_string(&settings).unwrap();
        assert!(text.contains("<TVDevice>default</TVDevice>") && linux_sound(&text).is_none());
        let storage = home.join(".var/app/info.cemu.Cemu/data/Cemu/mlc01/usr");
        assert!(storage.is_dir());
        // Cemu's own first settings, which hang every game.
        let own = |sound: u8| {
            format!("<Graphic><api>1</api></Graphic><Audio>\n<api>{sound}</api><TVDevice/></Audio>")
        };
        std::fs::write(&settings, own(0)).unwrap();
        assert!(first_start(&command, "cemu", &home).unwrap());
        assert_eq!(std::fs::read_to_string(&settings).unwrap(), own(3));
        // Nothing else of its own is ever touched, nor another emulator's.
        assert!(!first_start(&command, "cemu", &home).unwrap());
        std::fs::write(&settings, "mine").unwrap();
        assert!(!first_start(&command, "cemu", &home).unwrap());
        assert_eq!(std::fs::read_to_string(&settings).unwrap(), "mine");
        assert!(!first_start(&["dolphin-emu".into()], "dolphin", &home).unwrap());
    }

    #[test]
    #[cfg(target_os = "linux")]
    fn a_new_xemu_is_told_where_its_files_are() {
        let home = std::env::temp_dir().join(format!("rommarcade-xemu-{}", uuid::Uuid::new_v4()));
        let data = home.join(".var/app/app.xemu.xemu/data/xemu");
        let start = |disk: Option<&str>| {
            first_xemu(&home, true, || {
                let gone = || std::io::Error::other("offline");
                disk.map(|disk| disk.into()).ok_or_else(gone)
            })
        };
        // Without the chips there is nothing to start, so nothing is fetched.
        assert!(!start(None).unwrap());
        std::fs::create_dir_all(data.join("xemu")).unwrap();
        for file in ["mcpx_1.0.bin", "Complex_4627v1.03.bin"] {
            std::fs::write(data.join(file), "x").unwrap();
        }
        let settings = data.join("xemu/xemu.toml");
        let own = "[sys.files]\nbootrom_path = '/mine/mcpx.bin'\neeprom_path = '/e.bin'\n";
        std::fs::write(&settings, own).unwrap();
        // Without a hard drive xemu asks for its settings, as before.
        assert!(start(None).is_err());
        assert_eq!(std::fs::read_to_string(&settings).unwrap(), own);
        assert!(start(Some("disk")).unwrap());
        assert!(!start(None).unwrap());
        let text = std::fs::read_to_string(&settings).unwrap();
        assert!(text.starts_with(own), "{text}");
        let files = section_values(&text, "sys.files");
        let at = |name: &str| format!("'{}'", data.join(name).display());
        assert_eq!(files["flashrom_path"], at("Complex_4627v1.03.bin"));
        assert_eq!(files["hdd_path"], at("xbox_hdd.qcow2"));
        assert_eq!(section_values(&text, "general")["show_welcome"], "false");
        assert_eq!(std::fs::read(data.join("xbox_hdd.qcow2")).unwrap(), b"disk");
        std::fs::remove_dir_all(home).unwrap();
    }

    #[test]
    #[cfg(target_os = "linux")]
    fn rpcs3_installs_a_system_update_once_and_without_a_window() {
        let home = std::env::temp_dir().join(format!("rommarcade-ps3-{}", uuid::Uuid::new_v4()));
        let update = Path::new("/roms/bios/PS3UPDAT.PUP");
        let install = |line: &str| {
            let command: Vec<_> = line.split(' ').map(String::from).collect();
            firmware_command(&command, update, &home).map(|command| command.join(" "))
        };
        assert_eq!(
            install("flatpak run --filesystem=/roms net.rpcs3.RPCS3 --no-gui /roms/a").unwrap(),
            "flatpak run --filesystem=/roms --filesystem=/roms/bios:ro net.rpcs3.RPCS3 --headless \
             --installfw /roms/bios/PS3UPDAT.PUP"
        );
        let own = "/home/me/rpcs3.AppImage --no-gui /roms/a";
        assert_eq!(
            install(own).unwrap(),
            "/home/me/rpcs3.AppImage --headless --installfw /roms/bios/PS3UPDAT.PUP"
        );
        let version = home.join(".config/rpcs3").join(PS3_VERSION);
        std::fs::create_dir_all(version.parent().unwrap()).unwrap();
        std::fs::write(&version, "release:04.9000:").unwrap();
        assert_eq!(install(own), None);
    }

    #[test]
    #[cfg(target_os = "linux")]
    fn only_azahars_appimage_is_kept_on_x11() {
        assert!(needs_x11(&argv(
            "/home/me/Applications/azahar.AppImage -f a.3ds"
        )));
        assert!(!needs_x11(&argv(
            "/usr/bin/flatpak run org.azahar_emu.Azahar -f a.3ds"
        )));
        assert!(!needs_x11(&argv("retroarch a.nes")) && !needs_x11(&[]));
    }

    #[test]
    fn a_launch_that_died_names_the_missing_bios() {
        assert_eq!(missing_bios(&json!({"bios_missing": []})), "");
        let one = missing_bios(&json!({"bios_missing": ["bios_CD_U.bin"]}));
        assert!(one.contains("missing: bios_CD_U.bin. Add it"));
        let many = missing_bios(&json!({"bios_missing": ["a", "b", "c", "d"]}));
        assert!(many.contains("a and 3 more"));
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
        // Dolphin's command has `-C` settings of its own; only the same one counts.
        let whole = with(
            "/a/dolphin -C Dolphin.Analytics.Enabled=False -e g",
            "dolphin",
        );
        assert_eq!(
            whole,
            "/a/dolphin -C Dolphin.Display.Fullscreen=True -C Dolphin.Analytics.Enabled=False -e g"
        );
        assert_eq!(with(&whole, "dolphin"), whole);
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
