//! Whether this Linux window can play the Jukebox, and what to install.
//!
//! WebKitGTK has no audio of its own: it plays through the host's GStreamer
//! plugins, and locks the whole window up when the audio output is missing.  So
//! the page keeps Play off until this says the pieces are there.

use std::collections::HashSet;
use std::path::PathBuf;
use std::sync::{LazyLock, Mutex, PoisonError};
use std::time::{Duration, Instant};

use regex::Regex;
use serde_json::{json, Value};

use super::highscores::which;
use super::program;

const KEPT: Duration = Duration::from_secs(15);

/// Each element the Jukebox's formats need, and the package family it is in.
const ELEMENTS: [(&str, usize); 12] = [
    ("playbin", BASE),
    ("decodebin", BASE),
    ("appsrc", BASE),
    ("appsink", BASE),
    ("autoaudiosink", GOOD),
    ("mpegaudioparse", GOOD),
    ("id3demux", GOOD),
    ("flacparse", GOOD),
    ("wavparse", GOOD),
    ("qtdemux", GOOD),
    ("vorbisdec", BASE),
    ("opusdec", BASE),
];
/// Any one decoder of a group will do.
const DECODERS: [(&str, &[&str], usize); 3] = [
    (
        "MP3 decoder",
        &["avdec_mp3", "mpg123audiodec", "mad"],
        LIBAV,
    ),
    ("AAC decoder", &["avdec_aac", "faad", "fdkaacdec"], LIBAV),
    ("FLAC decoder", &["avdec_flac", "flacdec"], GOOD),
];
/// A game's video is H.264 as a rule.  Any of these, on top of the above.
const VIDEO: [&str; 7] = [
    "avdec_h264",
    "openh264dec",
    "vah264dec",
    "vaapih264dec",
    "v4l2h264dec",
    "v4l2slh264dec",
    "nvh264dec",
];
const BASE: usize = 0;
const GOOD: usize = 1;
const LIBAV: usize = 2;

/// A package manager, its install command, and its names for base, good, libav.
type Manager = (&'static str, &'static str, [&'static str; 3]);
const ARCH: [&str; 3] = ["gst-plugins-base", "gst-plugins-good", "gst-libav"];
const MANAGERS: [Manager; 5] = [
    ("pacman", "sudo pacman -S --needed", ARCH),
    (
        "apt-get",
        "sudo apt install",
        [
            "gstreamer1.0-plugins-base",
            "gstreamer1.0-plugins-good",
            "gstreamer1.0-libav",
        ],
    ),
    (
        "dnf",
        "sudo dnf install",
        [
            "gstreamer1-plugins-base",
            "gstreamer1-plugins-good",
            "gstreamer1-libav",
        ],
    ),
    (
        "zypper",
        "sudo zypper install",
        [
            "gstreamer-plugins-base",
            "gstreamer-plugins-good",
            "gstreamer-libav",
        ],
    ),
    ("apk", "sudo apk add", ARCH),
];
const UNKNOWN: Manager = (
    "",
    "",
    [
        "GStreamer base plugins",
        "GStreamer good plugins",
        "GStreamer libav plugins",
    ],
);

fn evaluate(has: &dyn Fn(&str) -> bool, manager: &Manager) -> Value {
    let (name, install, packages) = manager;
    let elements = ELEMENTS.iter().filter(|(element, _)| !has(element));
    let decoders = DECODERS
        .iter()
        .filter(|(_, options, _)| !options.iter().any(|option| has(option)));
    let missing: Vec<(&str, usize)> = elements
        .map(|(element, family)| (*element, *family))
        .chain(decoders.map(|(label, _, family)| (*label, *family)))
        .collect();
    let wanted: Vec<&str> = [BASE, GOOD, LIBAV]
        .into_iter()
        .filter(|family| missing.iter().any(|(_, needs)| needs == family))
        .map(|family| packages[family])
        .collect();
    let command = if install.is_empty() || wanted.is_empty() {
        String::new()
    } else {
        format!("{install} {}", wanted.join(" "))
    };
    json!({
        "ready": missing.is_empty(),
        "video": missing.is_empty() && VIDEO.iter().any(|decoder| has(decoder)),
        "missing_elements": missing.iter().map(|(name, _)| name).collect::<Vec<_>>(),
        "missing_packages": wanted,
        "install_command": command,
        "manager": name,
    })
}

/// The element names in `gst-inspect-1.0`'s `plugin:  element: description`.
fn listed(text: &str) -> HashSet<String> {
    static LINE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"(?m)^\s*[A-Za-z0-9_.-]+:\s+([A-Za-z0-9_-]+):").expect("a valid pattern")
    });
    let found = LINE.captures_iter(text);
    found.map(|found| found[1].to_string()).collect()
}

/// Debian ships `gst-inspect-1.0` apart from the plugins, so judge by the
/// plugin files when it is not there.
fn from_files(names: &[String], element: &str) -> bool {
    let has = |start: &str| names.iter().any(|name| name.starts_with(start));
    let base = has("libgstplayback") && has("libgstapp");
    let (good, libav) = (has("libgstautodetect"), has("libgstlibav"));
    let family = |families: &[(&str, usize)]| {
        let found = families.iter().find(|(name, _)| *name == element);
        found.map(|(_, family)| *family)
    };
    match family(&ELEMENTS) {
        Some(BASE) => base,
        Some(_) => good,
        None if VIDEO.contains(&element) => {
            libav || (element == "openh264dec" && has("libgstopenh264"))
        }
        None => DECODERS
            .iter()
            .filter(|(_, options, _)| options.contains(&element))
            .any(|(_, _, family)| libav || (*family == GOOD && good)),
    }
}

fn plugin_files() -> Vec<String> {
    let set = ["GST_PLUGIN_SYSTEM_PATH_1_0", "GST_PLUGIN_SYSTEM_PATH"]
        .into_iter()
        .filter_map(std::env::var_os)
        .map(|value| std::env::split_paths(&value).collect::<Vec<_>>())
        .map(|mut paths| {
            paths.retain(|path| !path.as_os_str().is_empty());
            paths
        })
        .find(|paths| !paths.is_empty());
    let folders = set.unwrap_or_else(|| {
        [
            "/usr/lib",
            "/usr/lib64",
            "/usr/lib/x86_64-linux-gnu",
            "/usr/lib/aarch64-linux-gnu",
            "/usr/local/lib",
        ]
        .map(|root| PathBuf::from(root).join("gstreamer-1.0"))
        .to_vec()
    });
    let entries = folders.iter().filter_map(|folder| folder.read_dir().ok());
    let entries = entries.flatten().flatten();
    entries
        .map(|entry| entry.file_name().to_string_lossy().into_owned())
        .collect()
}

/// Whether the window runs on a GStreamer shipped beside this app, where the
/// host's `gst-inspect` would describe another one.
fn bundled() -> bool {
    let libraries = std::env::var_os("LD_LIBRARY_PATH").unwrap_or_default();
    let mut folders: Vec<_> = std::env::split_paths(&libraries).collect();
    folders.retain(|path| !path.as_os_str().is_empty());
    let app = std::env::var_os("APPDIR").filter(|app| !app.is_empty());
    folders.extend(app.map(|app| PathBuf::from(app).join("usr/lib")));
    folders
        .iter()
        .any(|folder| folder.join("libgstreamer-1.0.so.0").exists())
}

fn inspect() -> Value {
    let found = MANAGERS.iter().find(|(name, ..)| which(name).is_some());
    let manager = found.unwrap_or(&UNKNOWN);
    let inspector = which("gst-inspect-1.0").filter(|_| !bundled());
    let Some(inspector) = inspector else {
        let names = plugin_files();
        return evaluate(&|element| from_files(&names, element), manager);
    };
    let inspector = inspector.to_string_lossy();
    let all = program::run(&[&inspector], Duration::from_secs(8));
    let names = listed(&all.out);
    if all.ok() && !names.is_empty() {
        return evaluate(&|element| names.contains(element), manager);
    }
    // An unusual listing must not block a machine that works: ask one by one.
    let has = |element: &str| program::run(&[&inspector, element], Duration::from_secs(4)).ok();
    evaluate(&has, manager)
}

/// What the Jukebox needs on this machine, kept for a few seconds.
pub fn check(fresh: bool) -> Value {
    static KEEP: Mutex<Option<(Instant, Value)>> = Mutex::new(None);
    if !cfg!(target_os = "linux") {
        return json!({"ready": true, "video": true});
    }
    let mut keep = KEEP.lock().unwrap_or_else(PoisonError::into_inner);
    if let Some((at, answer)) = keep.as_ref() {
        if !fresh && at.elapsed() < KEPT {
            return answer.clone();
        }
    }
    let answer = inspect();
    let told = keep.as_ref().map(|(_, answer)| answer);
    if answer["ready"] == false && told != Some(&answer) {
        eprintln!(
            "rommarcade: jukebox: missing {}; install {}",
            answer["missing_elements"], answer["missing_packages"]
        );
    }
    *keep = Some((Instant::now(), answer.clone()));
    answer
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_missing_piece_names_its_package() {
        let all = evaluate(&|_| true, &MANAGERS[0]);
        assert_eq!(all["ready"], true);
        assert_eq!(all["install_command"], "");
        assert_eq!(all["video"], true);
        let deaf = evaluate(&|element| !VIDEO.contains(&element), &MANAGERS[0]);
        assert_eq!(
            (&deaf["ready"], &deaf["video"]),
            (&json!(true), &json!(false))
        );
        let has = |element: &str| {
            !["autoaudiosink", "avdec_mp3", "mpg123audiodec", "mad"].contains(&element)
        };
        let some = evaluate(&has, &MANAGERS[1]);
        assert_eq!(
            (&some["ready"], &some["video"]),
            (&json!(false), &json!(false))
        );
        assert_eq!(
            some["missing_elements"],
            json!(["autoaudiosink", "MP3 decoder"])
        );
        assert_eq!(
            some["install_command"],
            "sudo apt install gstreamer1.0-plugins-good gstreamer1.0-libav"
        );
        let unknown = evaluate(&has, &UNKNOWN);
        assert_eq!(unknown["install_command"], "");
        assert_eq!(unknown["missing_packages"][0], "GStreamer good plugins");
    }

    #[test]
    fn elements_come_from_the_listing_or_the_plugin_files() {
        let text = "playback:  playbin: Player Bin 2\nstaticelements:  bin: Generic bin\n\nTotal count: 2\n";
        let names = listed(text);
        assert!(names.contains("playbin") && names.contains("bin") && names.len() == 2);
        let files = ["libgstplayback.so", "libgstapp.so", "libgstautodetect.so"].map(String::from);
        let has = |element: &str| from_files(&files, element);
        assert!(has("playbin") && has("qtdemux") && has("flacdec"));
        assert!(!has("avdec_h264") && !has("avdec_mp3") && !has("no-such-element"));
        assert!(!from_files(&files[..1], "playbin"));
    }
}
