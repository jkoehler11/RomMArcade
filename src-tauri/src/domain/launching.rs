//! How a launch reaches the screen: fullscreen flags, one set per emulator.
//!
//! Every flag was read off that emulator's own `--help`.  An emulator missing
//! from the table has no flag we trust, so it keeps its own window mode and the
//! settings page says so.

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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn an_emulator_is_known_by_its_id_its_file_or_a_fork_of_it() {
        assert_eq!(flags_for("/apps/DuckStation.AppImage"), ["-fullscreen"]);
        assert_eq!(flags_for("xemu-emu"), ["-full-screen"]);
        assert_eq!(flags_for("dolphin_emu"), flags_for("dolphin"));
        assert!(flags_for("mame").is_empty());
        assert!(flags_for("").is_empty());
    }
}
