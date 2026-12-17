//! AppImage's GStreamer plugin-search override is stale for this bundle (#506).
//!
//! AppImageKit's `AppRun` always exports `GST_PLUGIN_SYSTEM_PATH_1_0` and
//! `GST_PLUGIN_SYSTEM_PATH`, pointing at the AppDir's own `usr/lib/gstreamer*`
//! directories.  The AppImage no longer bundles GStreamer libraries or a plugin
//! directory (WebKitGTK uses the host's), and a set variable that names a
//! missing directory replaces GStreamer's compiled-in host search path, so the
//! webview would find no plugins at all.  Drop AppDir-only entries that are
//! not real directories before the webview (and the sidecar it feeds) spawn.

const GST_PATH_VARS: [&str; 2] = ["GST_PLUGIN_SYSTEM_PATH_1_0", "GST_PLUGIN_SYSTEM_PATH"];

/// The value a variable keeps once AppDir entries that are not real plugin
/// directories are dropped; `None` when nothing is left, so the variable is
/// removed and GStreamer falls back to its compiled-in host directory.
fn without_stale_appdir(value: &str, appdir: &std::path::Path) -> Option<String> {
    let kept: Vec<&str> = value
        .split(':')
        .filter(|entry| !entry.is_empty())
        .filter(|entry| {
            let path = std::path::Path::new(entry);
            !(path.starts_with(appdir) && !path.is_dir())
        })
        .collect();
    if kept.is_empty() {
        None
    } else {
        Some(kept.join(":"))
    }
}

/// Remove the AppRun-provided GStreamer search paths when they point inside
/// this AppImage and name no plugin directory.
pub fn clear_apprun_gstreamer_paths() {
    let Some(appdir) = std::env::var_os("APPDIR") else {
        return;
    };
    if appdir.is_empty() {
        return;
    }
    let appdir = std::path::PathBuf::from(appdir);
    for name in GST_PATH_VARS {
        let Ok(value) = std::env::var(name) else {
            continue;
        };
        match without_stale_appdir(&value, &appdir) {
            Some(cleaned) => std::env::set_var(name, cleaned),
            None => std::env::remove_var(name),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::Path;

    #[test]
    fn the_apprun_appdir_entry_is_dropped_when_it_names_no_directory() {
        let appdir = Path::new("/tmp/.mount_rommarcadeXYZ");
        assert_eq!(
            without_stale_appdir("/tmp/.mount_rommarcadeXYZ/usr/lib/gstreamer-1.0:", appdir),
            None
        );
        assert_eq!(
            without_stale_appdir("/tmp/.mount_rommarcadeXYZ/usr/lib/gstreamer:", appdir),
            None
        );
    }

    #[test]
    fn a_real_bundled_plugin_directory_is_kept() {
        let dir = std::env::temp_dir().join(format!("rommarcade-gst-test-{}", std::process::id()));
        let plugins = dir.join("usr/lib/gstreamer-1.0");
        std::fs::create_dir_all(&plugins).expect("temp plugin dir");
        let value = format!("{}:", plugins.display());
        assert_eq!(
            without_stale_appdir(&value, &dir),
            Some(plugins.display().to_string())
        );
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn host_and_other_entries_survive() {
        let appdir = Path::new("/tmp/.mount_x");
        assert_eq!(
            without_stale_appdir(
                "/usr/lib/gstreamer-1.0:/tmp/.mount_x/usr/lib/gstreamer-1.0",
                appdir
            ),
            Some("/usr/lib/gstreamer-1.0".to_string())
        );
        assert_eq!(
            without_stale_appdir("/usr/lib/gstreamer-1.0", appdir),
            Some("/usr/lib/gstreamer-1.0".to_string())
        );
    }
}
