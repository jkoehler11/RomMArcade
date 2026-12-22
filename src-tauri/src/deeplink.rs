//! Runtime URL-scheme registration and the status the shell publishes for it.
//!
//! Linux and Windows debug installs register `rommarcade://` on launch through
//! the deep-link plugin.  The result rides `app_status` so the About dialog can
//! say whether a link from RomM will open the app, instead of failing silently
//! in a log line (#467).

use serde::{Deserialize, Serialize};

/// Whether this process is the registered `rommarcade://` handler.
#[derive(Clone, Debug, Default, Deserialize, PartialEq, Eq, Serialize)]
pub struct DeeplinkStatus {
    pub registered: bool,
    /// Short, cause-shaped failure reason; `None` while registered and when the
    /// platform registers the scheme at install time and the handler is present.
    pub error: Option<String>,
}

impl DeeplinkStatus {
    pub fn registered() -> Self {
        Self {
            registered: true,
            error: None,
        }
    }

    pub fn failed(error: String) -> Self {
        Self {
            registered: false,
            error: Some(error),
        }
    }
}

/// The loader variables the AppImage runtime exports.  `xdg-mime` is a
/// `/bin/sh` script, and with the bundle's `LD_LIBRARY_PATH` in its
/// environment `/bin/sh` loads the bundled libreadline and dies with a symbol
/// lookup error before it can record the handler (#467).
#[cfg(target_os = "linux")]
const LOADER_ENV: [&str; 2] = ["LD_LIBRARY_PATH", "LD_PRELOAD"];

/// Restores the loader environment when dropped, even if the closure panics.
#[cfg(target_os = "linux")]
struct LoaderEnvGuard(Vec<(&'static str, Option<std::ffi::OsString>)>);

#[cfg(target_os = "linux")]
impl Drop for LoaderEnvGuard {
    fn drop(&mut self) {
        for (name, value) in &self.0 {
            match value {
                Some(value) => std::env::set_var(name, value),
                None => std::env::remove_var(name),
            }
        }
    }
}

/// Run `f` with the loader variables removed from this process and restore
/// them afterwards.  Used only synchronously around scheme registration in
/// setup, before the sidecar is spawned, so nothing we launch on purpose loses
/// its library path.
#[cfg(target_os = "linux")]
pub fn without_loader_env<T>(f: impl FnOnce() -> T) -> T {
    let saved: Vec<(&'static str, Option<std::ffi::OsString>)> = LOADER_ENV
        .iter()
        .map(|name| (*name, std::env::var_os(name)))
        .collect();
    let _guard = LoaderEnvGuard(saved);
    for name in LOADER_ENV {
        std::env::remove_var(name);
    }
    f()
}

/// A short cause for the About dialog, with no exit codes or errno strings.
#[cfg(any(target_os = "linux", windows))]
fn short_error(message: &str) -> String {
    if message.contains("xdg-mime") {
        "xdg-mime failed".to_string()
    } else if message.contains("update-desktop-database") {
        "update-desktop-database failed".to_string()
    } else {
        "the URL handler could not be registered".to_string()
    }
}

/// Whether an executable is the one inside a `Name.app/Contents/MacOS`.
#[cfg(any(target_os = "macos", test))]
fn in_app_bundle(exe: &std::path::Path) -> bool {
    let Some(folder) = exe.parent() else {
        return false;
    };
    folder.ends_with("Contents/MacOS")
        && folder
            .ancestors()
            .nth(2)
            .and_then(|bundle| bundle.extension())
            .is_some_and(|extension| extension == "app")
}

#[cfg(test)]
mod bundle_tests {
    use super::in_app_bundle;
    use std::path::Path;

    #[test]
    fn only_an_app_bundle_handles_links() {
        let app = "/Applications/RomMArcade.app/Contents/MacOS/RomMArcade";
        assert!(in_app_bundle(Path::new(app)));
        assert!(!in_app_bundle(Path::new("/tmp/target/release/RomMArcade")));
        assert!(!in_app_bundle(Path::new("/tmp/Contents/MacOS/RomMArcade")));
    }
}

/// Register the configured schemes (where the shell does it at runtime) and
/// report the outcome.  The full error stays in the log; the payload carries a
/// cause-shaped reason.
pub fn register(app: &tauri::App) -> DeeplinkStatus {
    #[cfg(any(target_os = "linux", windows))]
    use tauri_plugin_deep_link::DeepLinkExt;

    #[cfg(target_os = "linux")]
    {
        match without_loader_env(|| app.deep_link().register_all()) {
            Ok(()) => DeeplinkStatus::registered(),
            Err(error) => {
                let message = error.to_string();
                eprintln!("rommarcade: deep-link registration failed: {message}");
                DeeplinkStatus::failed(short_error(&message))
            }
        }
    }

    #[cfg(all(windows, debug_assertions))]
    {
        match app.deep_link().register_all() {
            Ok(()) => DeeplinkStatus::registered(),
            Err(error) => {
                let message = error.to_string();
                eprintln!("rommarcade: deep-link registration failed: {message}");
                DeeplinkStatus::failed(short_error(&message))
            }
        }
    }

    // A packaged Windows install registers the scheme from the installer, so
    // the shell asks whether the handler points at this executable.
    #[cfg(all(windows, not(debug_assertions)))]
    {
        match app.deep_link().is_registered("rommarcade") {
            Ok(registered) => DeeplinkStatus {
                registered,
                error: None,
            },
            Err(error) => {
                eprintln!("rommarcade: deep-link check failed: {error}");
                DeeplinkStatus::failed("the URL handler could not be checked".to_string())
            }
        }
    }

    // macOS reads the scheme from the app bundle's Info.plist, so a bundled app
    // is the handler and a bare executable never is.
    #[cfg(target_os = "macos")]
    {
        let _ = app;
        let bundled = std::env::current_exe().is_ok_and(|exe| in_app_bundle(&exe));
        DeeplinkStatus {
            registered: bundled,
            error: None,
        }
    }

    #[cfg(not(any(target_os = "linux", windows, target_os = "macos")))]
    {
        let _ = app;
        DeeplinkStatus::default()
    }
}

#[cfg(all(test, target_os = "linux"))]
mod tests {
    use super::*;
    use std::process::Command;

    #[test]
    fn without_loader_env_hides_the_variables_from_a_child_and_restores_them() {
        std::env::set_var("LD_LIBRARY_PATH", "/tmp/rommarcade-bundle/lib");
        let output = without_loader_env(|| {
            Command::new("/bin/sh")
                .arg("-c")
                .arg("printf %s \"${LD_LIBRARY_PATH:-}\"")
                .output()
                .expect("sh runs")
        });
        let seen = String::from_utf8_lossy(&output.stdout).to_string();
        assert_eq!(seen, "", "child inherited LD_LIBRARY_PATH: {seen}");
        assert_eq!(
            std::env::var("LD_LIBRARY_PATH").ok().as_deref(),
            Some("/tmp/rommarcade-bundle/lib"),
            "the process environment was not restored"
        );
        std::env::remove_var("LD_LIBRARY_PATH");
    }

    #[test]
    fn short_error_names_the_command_without_exit_codes() {
        assert_eq!(
            short_error("OS command `xdg-mime` failed: exit status: 127"),
            "xdg-mime failed"
        );
        assert_eq!(
            short_error("something else"),
            "the URL handler could not be registered"
        );
    }
}
