//! Filesystem locations, shared with the Python service byte for byte.
//!
//! Phase 5 requires config and data to stay where the Python app already keeps
//! them: `~/.config/rommarcade/config.json` and `~/.local/share/rommarcade`.
//! `ROMARCADE_HOME` overrides both for scratch runs, exactly as `config.py`
//! does, and the OS-native paths mirror `_config_base`/`_data_base`.

use std::path::PathBuf;

fn xdg(env_name: &str, fallback: &str) -> String {
    match std::env::var(env_name) {
        Ok(value) if !value.trim().is_empty() => value,
        _ => fallback.to_string(),
    }
}

pub(crate) fn home_dir() -> PathBuf {
    match std::env::var("HOME") {
        Ok(value) if !value.is_empty() => PathBuf::from(value),
        _ => PathBuf::from("."),
    }
}

fn config_base() -> PathBuf {
    if cfg!(target_os = "windows") {
        let root = std::env::var("APPDATA").unwrap_or_else(|_| home_dir().display().to_string());
        return PathBuf::from(root).join("RomMArcade");
    }
    if cfg!(target_os = "macos") {
        return home_dir()
            .join("Library")
            .join("Application Support")
            .join("RomMArcade");
    }
    PathBuf::from(xdg(
        "XDG_CONFIG_HOME",
        &home_dir().join(".config").display().to_string(),
    ))
    .join("rommarcade")
}

fn data_base() -> PathBuf {
    if cfg!(target_os = "windows") {
        let root = std::env::var("LOCALAPPDATA")
            .ok()
            .filter(|value| !value.is_empty())
            .or_else(|| {
                std::env::var("APPDATA")
                    .ok()
                    .filter(|value| !value.is_empty())
            })
            .unwrap_or_else(|| home_dir().display().to_string());
        return PathBuf::from(root).join("RomMArcade");
    }
    if cfg!(target_os = "macos") {
        return home_dir()
            .join("Library")
            .join("Application Support")
            .join("RomMArcade");
    }
    PathBuf::from(xdg(
        "XDG_DATA_HOME",
        &home_dir()
            .join(".local")
            .join("share")
            .display()
            .to_string(),
    ))
    .join("rommarcade")
}

fn home_override() -> Option<PathBuf> {
    std::env::var("ROMARCADE_HOME")
        .ok()
        .map(|value| value.trim().to_string())
        .filter(|value| !value.is_empty())
        .map(PathBuf::from)
        .or_else(test_home)
}

/// A test that names no folder gets one of its own: the test run used to move
/// the installed app to another port by writing its `front-port`.
fn test_home() -> Option<PathBuf> {
    cfg!(test)
        .then(|| std::env::temp_dir().join(format!("rommarcade-tests-{}", std::process::id())))
}

pub fn config_dir() -> PathBuf {
    // `os.path.abspath` on the override without requiring it to exist.
    match home_override() {
        Some(path) => std::path::absolute(&path).unwrap_or(path),
        None => config_base(),
    }
}

pub fn data_dir() -> PathBuf {
    match home_override() {
        Some(path) => std::path::absolute(&path).unwrap_or(path),
        None => data_base(),
    }
}

pub fn config_path() -> PathBuf {
    config_dir().join("config.json")
}

pub fn state_path() -> PathBuf {
    data_dir().join("state.json")
}

pub fn cache_dir() -> PathBuf {
    data_dir().join("cache")
}

pub fn log_path() -> PathBuf {
    data_dir().join("rommarcade.log")
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Mutex;

    // Environment variables are process-global; serialise the cases that set
    // them so a parallel test cannot observe another case's override.
    static ENV_LOCK: Mutex<()> = Mutex::new(());

    #[test]
    fn xdg_paths_are_the_ones_the_python_service_uses() {
        let _guard = ENV_LOCK.lock().unwrap();
        let previous_home = std::env::var("ROMARCADE_HOME").ok();
        let previous_cfg = std::env::var("XDG_CONFIG_HOME").ok();
        let previous_data = std::env::var("XDG_DATA_HOME").ok();
        std::env::remove_var("ROMARCADE_HOME");
        std::env::set_var("XDG_CONFIG_HOME", "/tmp/cfg-home");
        std::env::set_var("XDG_DATA_HOME", "/tmp/data-home");
        if !cfg!(target_os = "windows") && !cfg!(target_os = "macos") {
            assert_eq!(config_base(), PathBuf::from("/tmp/cfg-home/rommarcade"));
            assert_eq!(data_base(), PathBuf::from("/tmp/data-home/rommarcade"));
        }
        // No test may touch the real ones.
        assert_ne!(config_dir(), config_base());
        assert_ne!(data_dir(), data_base());
        match previous_cfg {
            Some(value) => std::env::set_var("XDG_CONFIG_HOME", value),
            None => std::env::remove_var("XDG_CONFIG_HOME"),
        }
        match previous_data {
            Some(value) => std::env::set_var("XDG_DATA_HOME", value),
            None => std::env::remove_var("XDG_DATA_HOME"),
        }
        match previous_home {
            Some(value) => std::env::set_var("ROMARCADE_HOME", value),
            None => std::env::remove_var("ROMARCADE_HOME"),
        }
    }

    #[test]
    fn rommarcade_home_overrides_both_roots() {
        let _guard = ENV_LOCK.lock().unwrap();
        let previous_home = std::env::var("ROMARCADE_HOME").ok();
        std::env::set_var("ROMARCADE_HOME", "/tmp/scratch-home");
        let expected = std::path::absolute("/tmp/scratch-home").unwrap();
        assert_eq!(config_dir(), expected);
        assert_eq!(data_dir(), expected);
        assert_eq!(config_path(), expected.join("config.json"));
        assert_eq!(state_path(), expected.join("state.json"));
        assert_eq!(log_path(), expected.join("rommarcade.log"));
        match previous_home {
            Some(value) => std::env::set_var("ROMARCADE_HOME", value),
            None => std::env::remove_var("ROMARCADE_HOME"),
        }
    }
}
