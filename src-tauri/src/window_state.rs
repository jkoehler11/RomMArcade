//! Trusted maximised state for the main window.
//!
//! On Linux the value comes from GTK's `window-state-event`, the signal that
//! flips `gtk_window.is_maximized()` — not from the `is_maximized()` read
//! itself, which races the window manager whenever the window is maximised by
//! a WM rule or session restore at map time.  Until that signal (or a
//! post-map read on a platform without it) has produced a value the state is
//! `None`: the frontend holds the control neutral rather than painting a
//! Maximize glyph the window is about to contradict.

use std::sync::{Arc, Mutex};
use tauri::{AppHandle, Emitter, Manager};

/// Event emitted to the webview whenever the trusted value changes.
pub const EVENT_MAXIMIZED: &str = "window-maximized";

/// Shared boot + change state for the main window.  `None` is "not known
/// yet", which is a distinct state from `Some(false)`.
#[derive(Clone, Default)]
pub struct WindowState {
    maximized: Arc<Mutex<Option<bool>>>,
}

impl WindowState {
    pub fn get(&self) -> Option<bool> {
        *self
            .maximized
            .lock()
            .unwrap_or_else(|error| error.into_inner())
    }

    /// Store a freshly observed value.  Returns true when it differs from
    /// what the frontend was last told (including the first `None` → value
    /// transition), so the caller knows whether to emit.
    pub fn set(&self, value: bool) -> bool {
        let mut guard = self
            .maximized
            .lock()
            .unwrap_or_else(|error| error.into_inner());
        let changed = *guard != Some(value);
        *guard = Some(value);
        changed
    }
}

/// Record an observation and notify the webview when it is news.
pub fn publish(app: &AppHandle, maximized: bool) {
    if app.state::<WindowState>().set(maximized) {
        let _ = app.emit(EVENT_MAXIMIZED, maximized);
    }
}

/// The maximised bit of a GDK window-state mask — the same bit
/// `gtk_window.is_maximized()` reads.
#[cfg(target_os = "linux")]
pub fn state_is_maximized(state: gtk::gdk::WindowState) -> bool {
    state.contains(gtk::gdk::WindowState::MAXIMIZED)
}

/// Hook the platform's own source of truth for window state.
///
/// Linux: connect GTK's `window-state-event` so boot and the unmaximize edge
/// share one signal, delivered at the moment the state bit changes instead of
/// a webview invoke round-trip after the resize.  Other platforms: no signal
/// exists, so publish the post-map `is_maximized()` read; the frontend's
/// resize backstop and resolve deadline cover the rest.
pub fn watch_main_window(app: &AppHandle) {
    let Some(window) = app.get_webview_window("main") else {
        eprintln!("rommarcade: window-state watch skipped: no main window");
        return;
    };

    #[cfg(target_os = "linux")]
    {
        use gtk::prelude::WidgetExt;
        match window.gtk_window() {
            Ok(gtk_window) => {
                let app = app.clone();
                gtk_window.connect_window_state_event(move |_, event| {
                    publish(&app, state_is_maximized(event.new_window_state()));
                    gtk::glib::Propagation::Proceed
                });
            }
            Err(error) => eprintln!("rommarcade: window-state signal unavailable: {error}"),
        }
    }

    #[cfg(not(target_os = "linux"))]
    {
        match window.is_maximized() {
            Ok(maximized) => publish(app, maximized),
            Err(error) => eprintln!("rommarcade: post-map max state unavailable: {error}"),
        }
    }
}

/// The value `app_status` reports.
///
/// Linux returns only what the GTK signal (or an explicit update) has
/// recorded — never a live `is_maximized()` read, because that races the WM
/// at boot.  Other platforms fall back to the post-map read.
pub fn status_value(window: &tauri::WebviewWindow, state: &WindowState) -> Option<bool> {
    #[cfg(target_os = "linux")]
    {
        let _ = window;
        state.get()
    }
    #[cfg(not(target_os = "linux"))]
    {
        let _ = state;
        window.is_maximized().ok()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn state_starts_unknown_and_reports_only_changes() {
        let state = WindowState::default();
        assert_eq!(state.get(), None);
        // First value is news even when false: the frontend was neutral.
        assert!(state.set(false));
        assert_eq!(state.get(), Some(false));
        // Same value again is not news.
        assert!(!state.set(false));
        assert!(state.set(true));
        assert_eq!(state.get(), Some(true));
        assert!(!state.set(true));
        assert!(state.set(false));
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn maximized_bit_is_read_from_the_gdk_state_mask() {
        use gtk::gdk::WindowState;
        assert!(state_is_maximized(WindowState::MAXIMIZED));
        assert!(state_is_maximized(
            WindowState::MAXIMIZED | WindowState::FOCUSED
        ));
        assert!(!state_is_maximized(WindowState::empty()));
        assert!(!state_is_maximized(
            WindowState::FOCUSED | WindowState::TILED
        ));
    }
}
