//! Native window controls behind the `/api/window/*` routes.
//!
//! The Tauri shell owns the window, so the titlebar controls act on the
//! `WebviewWindow` directly and answer the same payloads the Python desktop
//! shell's `window_control` hook returned.

use serde_json::{json, Value};

use crate::commands::core::CommandError;

#[cfg(desktop)]
fn window_error(error: tauri::Error) -> CommandError {
    CommandError::new(500, error.to_string())
}

/// `fullscreen` from a request body: absent or null means toggle.
fn fullscreen_wanted(body: Option<&Value>) -> Option<bool> {
    match body.and_then(|value| value.get("fullscreen")) {
        None | Some(Value::Null) => None,
        Some(other) => Some(crate::domain::config::truthy(other)),
    }
}

#[cfg(desktop)]
fn set_fullscreen(
    window: &tauri::WebviewWindow,
    wanted: Option<bool>,
) -> Result<Value, CommandError> {
    let target = match wanted {
        Some(value) => value,
        None => !window.is_fullscreen().map_err(window_error)?,
    };
    window.set_fullscreen(target).map_err(window_error)?;
    Ok(json!({"supported": true, "fullscreen": target}))
}

/// A phone's window is the screen: there is nothing to size, move or close,
/// and the page hides those controls when it reads `supported: false`.
#[cfg(mobile)]
fn set_fullscreen(
    _window: &tauri::WebviewWindow,
    _wanted: Option<bool>,
) -> Result<Value, CommandError> {
    Ok(json!({"supported": false, "fullscreen": true}))
}

#[cfg(mobile)]
#[tauri::command]
pub fn core_window_action(
    window: tauri::WebviewWindow,
    action: String,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    match action.as_str() {
        "minimize" | "maximize" | "restore" | "close" | "drag" => Ok(json!({"supported": false})),
        "fullscreen" => set_fullscreen(&window, fullscreen_wanted(body.as_ref())),
        _ => Err(CommandError::new(400, "Unknown window action.")),
    }
}

#[cfg(desktop)]
#[tauri::command]
pub fn core_window_action(
    window: tauri::WebviewWindow,
    action: String,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    match action.as_str() {
        "minimize" => {
            window.minimize().map_err(window_error)?;
            Ok(json!({"supported": true}))
        }
        "maximize" => {
            // The titlebar's Maximize and Restore buttons share one toggle
            // action, like the Python shell's `toggle_maximize` branch.
            let before = window.is_maximized().map_err(window_error)?;
            if before {
                window.unmaximize().map_err(window_error)?;
            } else {
                window.maximize().map_err(window_error)?;
            }
            Ok(json!({"supported": true, "maximized": !before}))
        }
        "restore" => {
            window.unmaximize().map_err(window_error)?;
            Ok(json!({"supported": true, "maximized": false}))
        }
        "close" => {
            window.close().map_err(window_error)?;
            Ok(json!({"supported": true}))
        }
        "drag" => {
            window.start_dragging().map_err(window_error)?;
            Ok(json!({"supported": true}))
        }
        "fullscreen" => set_fullscreen(&window, fullscreen_wanted(body.as_ref())),
        _ => Err(CommandError::new(400, "Unknown window action.")),
    }
}

#[tauri::command]
pub fn core_window_fullscreen(
    window: tauri::WebviewWindow,
    body: Option<Value>,
) -> Result<Value, CommandError> {
    set_fullscreen(&window, fullscreen_wanted(body.as_ref()))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fullscreen_wanted_reads_null_missing_and_truthy_values() {
        assert_eq!(fullscreen_wanted(None), None);
        assert_eq!(fullscreen_wanted(Some(&json!({}))), None);
        assert_eq!(fullscreen_wanted(Some(&json!({"fullscreen": null}))), None);
        assert_eq!(
            fullscreen_wanted(Some(&json!({"fullscreen": true}))),
            Some(true)
        );
        assert_eq!(
            fullscreen_wanted(Some(&json!({"fullscreen": false}))),
            Some(false)
        );
        assert_eq!(
            fullscreen_wanted(Some(&json!({"fullscreen": 1}))),
            Some(true)
        );
        assert_eq!(
            fullscreen_wanted(Some(&json!({"fullscreen": 0}))),
            Some(false)
        );
    }
}

/// Open Android's "All files access" page for RomMArcade.  Emulators read
/// games from shared storage; Play asks for it in a modal when it is missing.
#[tauri::command]
pub fn core_android_ask_storage() -> Result<Value, CommandError> {
    #[cfg(target_os = "android")]
    {
        let opened = crate::android::ask_storage();
        Ok(json!({
            "opened": opened, "granted": crate::android::storage_granted(),
            "command": crate::android::STORAGE_COMMAND,
        }))
    }
    #[cfg(not(target_os = "android"))]
    {
        Err(CommandError::new(
            409,
            "Only the Android app asks for file access.",
        ))
    }
}

/// Whether RomMArcade may use shared storage.  Everywhere but Android it may.
#[tauri::command]
pub fn core_android_storage() -> Value {
    #[cfg(target_os = "android")]
    let granted = crate::android::storage_granted();
    #[cfg(not(target_os = "android"))]
    let granted = true;
    json!({"granted": granted})
}

/// OK on a text field on a TV.  A page can only ask for the keyboard by moving
/// the focus, and the remote is on the field already.
#[tauri::command]
pub fn core_android_keyboard() -> Result<Value, CommandError> {
    #[cfg(target_os = "android")]
    {
        crate::android::show_keyboard().map_err(|error| CommandError::new(409, error))?;
        Ok(json!({"shown": true}))
    }
    #[cfg(not(target_os = "android"))]
    {
        Err(CommandError::new(
            409,
            "Only the Android app opens a keyboard.",
        ))
    }
}

/// Back on the first screen of a TV: put the app away, as TV apps do.
#[tauri::command]
pub fn core_android_leave() -> Result<Value, CommandError> {
    #[cfg(target_os = "android")]
    {
        crate::android::leave().map_err(|error| CommandError::new(409, error))?;
        Ok(json!({"left": true}))
    }
    #[cfg(not(target_os = "android"))]
    {
        Err(CommandError::new(
            409,
            "Only the Android app leaves this way.",
        ))
    }
}

/// Open a store listing or download page for an emulator the player installs
/// there.  A TV has no browser: `apk.rs` installs the emulator's own build.
#[tauri::command]
pub fn core_android_open_url(url: String) -> Result<Value, CommandError> {
    #[cfg(target_os = "android")]
    {
        crate::android::open_url(&url).map_err(|error| CommandError::new(409, error))?;
        Ok(json!({"opened": url}))
    }
    #[cfg(not(target_os = "android"))]
    {
        let _ = url;
        Err(CommandError::new(
            409,
            "Only the Android app opens emulator install pages.",
        ))
    }
}

/// Open another Android app at its own start screen: RetroArch, so the player
/// can download a missing core.  There is no other app to open on a desktop.
#[tauri::command]
pub fn core_android_open_app(package: String) -> Result<Value, CommandError> {
    #[cfg(target_os = "android")]
    {
        crate::android::open_app(&package).map_err(|error| CommandError::new(409, error))?;
        Ok(json!({"opened": package}))
    }
    #[cfg(not(target_os = "android"))]
    {
        let _ = package;
        Err(CommandError::new(
            409,
            "Only the Android app opens other apps.",
        ))
    }
}
