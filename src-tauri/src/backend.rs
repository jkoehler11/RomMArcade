//! Where the window gets its page from: the app's own loopback server.
//!
//! The window is created on that server's address.  When the server cannot
//! start, the window opens the bundle inside the app instead, which says why
//! and offers to try again (#461).

use std::sync::{Arc, Mutex, PoisonError};

use tauri::{AppHandle, Manager, WebviewUrl, WebviewWindowBuilder};

use crate::commands::core::CoreState;
use crate::front::Front;

#[derive(Default)]
pub struct Service {
    /// Why there is no server; `None` while one runs.
    error: Mutex<Option<String>>,
}

impl Service {
    pub fn error(&self) -> Option<String> {
        let error = self.error.lock().unwrap_or_else(PoisonError::into_inner);
        error.clone()
    }

    /// Start the server, and answer its address.
    fn start(&self, app: &AppHandle) -> Option<String> {
        let resolver = app.asset_resolver();
        let core = app.state::<Arc<CoreState>>().inner().clone();
        let front = Front::start(
            core,
            Box::new(move |name| {
                let asset = resolver.get(name.to_string())?;
                Some((asset.bytes, asset.mime_type))
            }),
        );
        let (url, error) = match front {
            Ok(front) => (Some(front.url()), None),
            Err(error) => {
                println!("rommarcade: front: {error}");
                let reason = format!("could not open a local port: {error}");
                (None, Some(reason))
            }
        };
        *self.error.lock().unwrap_or_else(PoisonError::into_inner) = error;
        url
    }

    /// Create the main window.  `cabinet` opens it on the cabinet page, full
    /// screen.
    pub fn open(&self, app: &AppHandle, cabinet: bool) -> tauri::Result<()> {
        let mut config = app.config().app.windows[0].clone();
        let big_picture = !cabinet && starts_in_big_picture(app);
        if let Some(url) = self.start(app) {
            let page = start_page(cabinet, big_picture);
            let page = format!("{url}{page}").parse();
            config.url = WebviewUrl::External(page.map_err(tauri::Error::InvalidUrl)?);
        }
        let window = WebviewWindowBuilder::from_config(app, &config)?;
        // An Android app always fills the screen.
        #[cfg(desktop)]
        let window = window.fullscreen(cabinet || big_picture);
        window.build()?;
        Ok(())
    }

    /// Try again from the page that says the server did not start.
    pub fn retry(&self, app: &AppHandle) {
        if self.error().is_none() {
            return;
        }
        if let Some(url) = self.start(app) {
            show(app, &url);
        }
    }
}

/// "Open in Big Picture when RomMArcade starts" (#623): an arcade opens on
/// Big Picture without a PIN lock.  The phone app always opens on its library.
fn starts_in_big_picture(app: &AppHandle) -> bool {
    if cfg!(mobile) {
        return false;
    }
    let core = app.state::<Arc<CoreState>>();
    core.status.config().start_big_picture()
}

/// The page the window opens on.  Big Picture opens as a view (`free=1`), so
/// leaving it lands in the app rather than asking for a PIN that was never set.
fn start_page(cabinet: bool, big_picture: bool) -> &'static str {
    if cabinet {
        "kiosk"
    } else if big_picture {
        "bigpicture?free=1"
    } else {
        ""
    }
}

fn show(app: &AppHandle, url: &str) {
    let (Some(window), Ok(url)) = (app.get_webview_window("main"), url.parse()) else {
        return;
    };
    if let Err(error) = window.navigate(url) {
        println!("rommarcade: could not open {error}");
    }
}

/// `rommarcade kiosk` while the app already runs: lock this one.
pub fn show_cabinet(app: &AppHandle) {
    let Some(window) = app.get_webview_window("main") else {
        return;
    };
    if let Ok(mut url) = window.url() {
        url.set_path("/kiosk");
        url.set_fragment(None);
        show(app, url.as_str());
    }
    #[cfg(desktop)]
    let _ = window.set_fullscreen(true);
}

#[cfg(test)]
mod tests {
    use super::start_page;

    #[test]
    fn the_window_opens_on_the_cabinet_big_picture_or_the_library() {
        assert_eq!(start_page(true, true), "kiosk");
        assert_eq!(start_page(false, true), "bigpicture?free=1");
        assert_eq!(start_page(false, false), "");
    }
}
