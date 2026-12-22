//! The desktop tray icon: a background home for RomMArcade.
//!
//! Closing the main window hides it here instead of quitting; the sidecar
//! keeps running so downloads, installs and uploads carry on. A left click
//! brings the window back, and the right-click menu opens the main places in
//! the app or quits for real. Mirrors the launcher pattern the user asked for
//! (RecompLauncher's `tray.rs`), with RomMArcade's own destinations.

use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager};

pub const TRAY_ID: &str = "main";

#[derive(Debug, PartialEq, Eq)]
pub enum TrayAction {
    Show,
    Navigate(&'static str),
    Quit,
    Ignore,
}

/// Maps a menu item id to the one thing it does.  Kept pure so the ids the
/// menu builds and the routes the window receives can be tested without a
/// running tray.
pub fn action_for(id: &str) -> TrayAction {
    match id {
        "open" => TrayAction::Show,
        "go:home" => TrayAction::Navigate("/"),
        "go:library" => TrayAction::Navigate("/library"),
        "go:installed" => TrayAction::Navigate("/installed"),
        "go:activities" => TrayAction::Navigate("/activities"),
        "go:emulators" => TrayAction::Navigate("/emulators"),
        "go:settings" => TrayAction::Navigate("/settings"),
        "quit" => TrayAction::Quit,
        _ => TrayAction::Ignore,
    }
}

fn menu(app: &AppHandle) -> tauri::Result<Menu<tauri::Wry>> {
    let m = Menu::new(app)?;
    m.append(&MenuItem::with_id(
        app,
        "open",
        "Open RomMArcade",
        true,
        None::<&str>,
    )?)?;
    m.append(&PredefinedMenuItem::separator(app)?)?;
    for (id, label) in [
        ("go:home", "Home"),
        ("go:library", "Library"),
        ("go:installed", "Installed"),
        ("go:activities", "Activities"),
        ("go:emulators", "Emulators"),
        ("go:settings", "Settings"),
    ] {
        m.append(&MenuItem::with_id(app, id, label, true, None::<&str>)?)?;
    }
    m.append(&PredefinedMenuItem::separator(app)?)?;
    m.append(&MenuItem::with_id(
        app,
        "quit",
        "Quit RomMArcade",
        true,
        None::<&str>,
    )?)?;
    Ok(m)
}

/// Bring the one window back from hidden, minimized or behind other windows.
pub fn show_main(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
    }
}

fn picked(app: &AppHandle, id: &str) {
    match action_for(id) {
        TrayAction::Show => show_main(app),
        TrayAction::Navigate(path) => {
            show_main(app);
            let _ = app.emit("tray-navigate", path);
        }
        TrayAction::Quit => {
            crate::window_geometry::flush(app);
            app.exit(0);
        }
        TrayAction::Ignore => {}
    }
}

pub fn start(app: &AppHandle) -> tauri::Result<()> {
    let icon = tauri::include_image!("icons/tray.png");
    TrayIconBuilder::with_id(TRAY_ID)
        .icon(icon)
        .tooltip("RomMArcade")
        .menu(&menu(app)?)
        .show_menu_on_left_click(false)
        .on_menu_event(|app, event| picked(app, event.id().as_ref()))
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = event
            {
                show_main(tray.app_handle());
            }
        })
        .build(app)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn menu_ids_map_to_their_actions() {
        assert_eq!(action_for("open"), TrayAction::Show);
        assert_eq!(action_for("quit"), TrayAction::Quit);
        assert_eq!(action_for("go:home"), TrayAction::Navigate("/"));
        assert_eq!(action_for("go:library"), TrayAction::Navigate("/library"));
        assert_eq!(
            action_for("go:installed"),
            TrayAction::Navigate("/installed")
        );
        assert_eq!(
            action_for("go:activities"),
            TrayAction::Navigate("/activities")
        );
        assert_eq!(
            action_for("go:emulators"),
            TrayAction::Navigate("/emulators")
        );
        assert_eq!(action_for("go:settings"), TrayAction::Navigate("/settings"));
        assert_eq!(action_for("something-else"), TrayAction::Ignore);
    }

    #[test]
    fn tray_icon_is_embedded() {
        let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("icons")
            .join("tray.png");
        assert!(path.is_file(), "missing {}", path.display());
    }
}
