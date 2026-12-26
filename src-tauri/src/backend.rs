//! Where the window gets its page from: the app's own loopback server.
//!
//! The window is created on that server's address.  When the server cannot
//! start, the window opens the bundle inside the app instead, which says why
//! and offers to try again (#461).

use std::sync::{Arc, Mutex, PoisonError};

use tauri::{AppHandle, Manager, WebviewUrl, WebviewWindowBuilder};

use crate::cli::Opens;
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
        #[cfg(target_os = "linux")]
        if let Ok(data) = app.path().app_local_data_dir() {
            let settings = crate::domain::page_settings::path();
            crate::domain::old_storage::import(&data.join("localstorage"), &settings);
        }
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

    /// Create the main window as the command line asked for it.
    pub fn open(&self, app: &AppHandle, opens: Opens) -> tauri::Result<()> {
        let mut config = app.config().app.windows[0].clone();
        let start = start_for(app, opens);
        if let Some(url) = self.start(app) {
            let page = format!("{url}{}", start.page()).parse();
            config.url = WebviewUrl::External(page.map_err(tauri::Error::InvalidUrl)?);
        }
        // First run is its own window, sized for the setup.  It has the whole
        // screen only when the command line asked for Big Picture or the
        // cabinet; the setting takes the screen once setup is done.
        if matches!(start, Start::FirstRun(_)) {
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
        let window = {
            let core = app.state::<Arc<CoreState>>().inner().clone();
            window
                .fullscreen(start.fullscreen())
                .on_new_window(move |url, _| {
                    // A browser is a way out of a locked cabinet.
                    if core.operator.writes_allowed(core.status.config()) {
                        crate::links::open(&url);
                    }
                    tauri::webview::NewWindowResponse::Deny
                })
        };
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
            } else if !start.fullscreen() {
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
    if is_phone() {
        return false;
    }
    let core = app.state::<Arc<CoreState>>();
    core.status.config().start_big_picture()
}

/// The phone app is played as itself; a TV is set up and opened as an arcade.
fn is_phone() -> bool {
    cfg!(mobile) && !crate::is_tv()
}

/// The first-run window: room for the setup's two cards and its QR code.
const FIRST_RUN_SIZE: (f64, f64) = (1100.0, 780.0);

/// No server yet on a computer, or a setup that was closed half way: the window
/// opens on the first-run setup.  The phone app has its own first screen inside
/// the app.
fn first_run(app: &AppHandle) -> bool {
    if is_phone() {
        return false;
    }
    let core = app.state::<Arc<CoreState>>();
    core.status.config().needs_setup()
}

/// What the window opens as.
#[derive(Debug, PartialEq, Eq)]
enum Start {
    /// A PIN-locked cabinet: it says so itself when it has no server.
    Cabinet,
    /// The setup, and what the command line wants once it is done.
    FirstRun(Opens),
    BigPicture,
    Library,
}

fn start_for(app: &AppHandle, opens: Opens) -> Start {
    // A TV has no command line: its setup leads to Big Picture, as
    // `rommarcade bigpicture` does.
    if crate::is_tv() && first_run(app) {
        return Start::FirstRun(Opens::BigPicture);
    }
    let core = app.state::<Arc<CoreState>>();
    let has_pin = core.status.config().has_lock_pin();
    start_of(opens, first_run(app), starts_in_big_picture(app), has_pin)
}

fn start_of(opens: Opens, first_run: bool, big_picture: bool, has_pin: bool) -> Start {
    match opens {
        // A PIN is asked for before anything can be set up.
        Opens::Cabinet if !first_run || has_pin => Start::Cabinet,
        _ if first_run => Start::FirstRun(opens),
        Opens::BigPicture => Start::BigPicture,
        _ if big_picture => Start::BigPicture,
        _ => Start::Library,
    }
}

impl Start {
    /// The page the window opens on.  Big Picture opens as a view (`free=1`),
    /// so leaving it lands in the app rather than asking for a PIN that was
    /// never set.
    fn page(&self) -> &'static str {
        match self {
            Start::Cabinet => "kiosk",
            Start::FirstRun(Opens::Window) => "setup",
            Start::FirstRun(Opens::BigPicture) => "setup?then=bigpicture",
            Start::FirstRun(Opens::Cabinet) => "setup?then=kiosk",
            Start::BigPicture => "bigpicture?free=1",
            Start::Library => "",
        }
    }

    #[cfg(desktop)]
    fn fullscreen(&self) -> bool {
        !matches!(self, Start::Library | Start::FirstRun(Opens::Window))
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

/// `rommarcade kiosk` or `bigpicture` while the app already runs: this one
/// becomes it.
pub fn show_as(app: &AppHandle, opens: Opens) {
    let Some(window) = app.get_webview_window("main") else {
        return;
    };
    if let Ok(mut url) = window.url() {
        let page = start_for(app, opens).page();
        let (path, query) = match page.split_once('?') {
            Some((path, query)) => (path, Some(query)),
            None => (page, None),
        };
        url.set_path(path);
        url.set_query(query);
        url.set_fragment(None);
        show(app, url.as_str());
    }
    #[cfg(desktop)]
    let _ = window.set_fullscreen(true);
}

#[cfg(test)]
mod tests {
    use super::{start_of, Start};
    use crate::cli::Opens;

    #[test]
    fn the_window_opens_on_the_cabinet_first_run_big_picture_or_the_library() {
        let first = |opens| start_of(opens, true, true, false);
        // Set to open in Big Picture with no server yet: the setup, in a window.
        assert_eq!(first(Opens::Window), Start::FirstRun(Opens::Window));
        assert_eq!(first(Opens::BigPicture), Start::FirstRun(Opens::BigPicture));
        assert_eq!(first(Opens::Cabinet), Start::FirstRun(Opens::Cabinet));
        let ready = |opens, setting| start_of(opens, false, setting, false);
        assert_eq!(ready(Opens::Cabinet, true), Start::Cabinet);
        assert_eq!(ready(Opens::BigPicture, false), Start::BigPicture);
        assert_eq!(ready(Opens::Window, true), Start::BigPicture);
        assert_eq!(ready(Opens::Window, false), Start::Library);
        assert_eq!(Start::Cabinet.page(), "kiosk");
        assert_eq!(Start::FirstRun(Opens::Window).page(), "setup");
        assert_eq!(Start::BigPicture.page(), "bigpicture?free=1");
        assert_eq!(Start::Library.page(), "");
    }

    #[test]
    fn a_cabinet_with_a_pin_is_not_set_up_without_it() {
        assert_eq!(start_of(Opens::Cabinet, true, false, true), Start::Cabinet);
    }

    #[test]
    fn setup_has_the_screen_only_when_the_command_line_asked() {
        assert!(!Start::FirstRun(Opens::Window).fullscreen());
        assert!(Start::FirstRun(Opens::BigPicture).fullscreen());
        assert!(Start::FirstRun(Opens::Cabinet).fullscreen());
        assert!(Start::Cabinet.fullscreen() && Start::BigPicture.fullscreen());
        assert!(!Start::Library.fullscreen());
    }
}
