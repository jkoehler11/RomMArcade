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
        let start = start_of(cabinet, first_run(app), starts_in_big_picture(app));
        if let Some(url) = self.start(app) {
            let page = format!("{url}{}", start.page()).parse();
            config.url = WebviewUrl::External(page.map_err(tauri::Error::InvalidUrl)?);
        }
        // First run is its own window, sized for the setup and never full
        // screen, whatever Big Picture setting it starts with; Big Picture
        // takes the screen once setup is done.
        if start == Start::FirstRun {
            (config.width, config.height) = FIRST_RUN_SIZE;
            config.center = true;
            config.maximized = false;
        }
        // The library window restores its saved outer rect (#643).  First run
        // and the fullscreen starts keep their own geometry.
        let mut restore: Option<crate::window_geometry::Saved> = None;
        if start == Start::Library {
            let core = app.state::<Arc<CoreState>>();
            let saved = crate::window_geometry::parse(&core.status.config().window_geometry());
            if !saved.is_empty() {
                // Stay hidden until the rect is applied: no flash at the
                // default size before moving to the saved one.
                config.visible = false;
                restore = Some(saved);
            }
        }
        let window = WebviewWindowBuilder::from_config(app, &config)?;
        // An Android app always fills the screen.
        #[cfg(desktop)]
        let window = window.fullscreen(matches!(start, Start::Cabinet | Start::BigPicture));
        let built = window.build()?;
        #[cfg(desktop)]
        {
            if let Some(saved) = restore.as_ref() {
                crate::window_geometry::restore(&built, saved);
                let _ = built.show();
                if saved.maximized {
                    // After map: a GTK maximize request sent before the window
                    // is shown is dropped.
                    crate::window_geometry::maximize_after_map(built.clone());
                }
            } else if matches!(start, Start::Library | Start::FirstRun) {
                // No saved rect (or the first-run window): keep the configured
                // size unless it does not fit this display (#558, and the
                // first-run window is the one with no titlebar to drag back).
                crate::window_geometry::fit_default(built.clone());
            }
        }
        #[cfg(not(desktop))]
        let _ = (&built, restore);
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

/// The first-run window: room for the setup's two cards and its QR code.
const FIRST_RUN_SIZE: (f64, f64) = (1100.0, 780.0);

/// No server yet on a computer: the window opens on the first-run setup.  The
/// phone app has its own first screen inside the app.
fn first_run(app: &AppHandle) -> bool {
    if cfg!(mobile) {
        return false;
    }
    let core = app.state::<Arc<CoreState>>();
    core.status.config().active_server().is_none()
}

/// What the window opens as.
#[derive(Debug, PartialEq, Eq)]
enum Start {
    /// A PIN-locked cabinet: it says so itself when it has no server.
    Cabinet,
    FirstRun,
    BigPicture,
    Library,
}

fn start_of(cabinet: bool, first_run: bool, big_picture: bool) -> Start {
    if cabinet {
        Start::Cabinet
    } else if first_run {
        Start::FirstRun
    } else if big_picture {
        Start::BigPicture
    } else {
        Start::Library
    }
}

impl Start {
    /// The page the window opens on.  Big Picture opens as a view (`free=1`),
    /// so leaving it lands in the app rather than asking for a PIN that was
    /// never set.
    fn page(&self) -> &'static str {
        match self {
            Start::Cabinet => "kiosk",
            Start::FirstRun => "setup",
            Start::BigPicture => "bigpicture?free=1",
            Start::Library => "",
        }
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
    use super::{start_of, Start};

    #[test]
    fn the_window_opens_on_the_cabinet_first_run_big_picture_or_the_library() {
        assert_eq!(start_of(true, true, true), Start::Cabinet);
        // Set to open in Big Picture with no server yet: the first-run window.
        assert_eq!(start_of(false, true, true), Start::FirstRun);
        assert_eq!(start_of(false, true, false), Start::FirstRun);
        assert_eq!(start_of(false, false, true), Start::BigPicture);
        assert_eq!(start_of(false, false, false), Start::Library);
        assert_eq!(Start::Cabinet.page(), "kiosk");
        assert_eq!(Start::FirstRun.page(), "setup");
        assert_eq!(Start::BigPicture.page(), "bigpicture?free=1");
        assert_eq!(Start::Library.page(), "");
    }
}
