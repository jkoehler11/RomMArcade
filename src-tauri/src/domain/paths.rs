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

fn home_dir() -> PathBuf {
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
            assert_eq!(config_dir(), PathBuf::from("/tmp/cfg-home/rommarcade"));
            assert_eq!(data_dir(), PathBuf::from("/tmp/data-home/rommarcade"));
            assert_eq!(
                config_path(),
                PathBuf::from("/tmp/cfg-home/rommarcade/config.json")
            );
            assert_eq!(
                state_path(),
                PathBuf::from("/tmp/data-home/rommarcade/state.json")
            );
        }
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
        assert_eq!(config_dir(), PathBuf::from("/tmp/scratch-home"));
        assert_eq!(data_dir(), PathBuf::from("/tmp/scratch-home"));
        assert_eq!(
            config_path(),
            PathBuf::from("/tmp/scratch-home/config.json")
        );
        assert_eq!(
            log_path(),
            PathBuf::from("/tmp/scratch-home/rommarcade.log")
        );
        match previous_home {
            Some(value) => std::env::set_var("ROMARCADE_HOME", value),
            None => std::env::remove_var("ROMARCADE_HOME"),
        }
    }
}
