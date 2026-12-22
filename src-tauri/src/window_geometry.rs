//! The main window's saved geometry (#643).
//!
//! The Python shell's `GeometrySaver` was not carried into the Rust core, so
//! the window opened at the static `tauri.conf.json` size and never wrote a
//! resize back.  This module reads `web.window` on boot, clamps it onto the
//! current displays, and keeps it current while the app runs.
//!
//! Units and edges:
//!
//! - `web.window` holds the **outer** rect (what `outer_position()` /
//!   `outer_size()` report) in logical pixels.  Tauri's setters size the inner
//!   client area and a frameless window still carries an invisible frame on
//!   Windows, so restoring passes `outer - frame` to `set_size` or the saved
//!   width shrinks every launch (#562).
//! - A maximised window's outer rect is the work area, which is not a rect to
//!   restore into.  Saving records `maximized: true` and leaves the restored
//!   rect alone; unmaximising writes the restored rect back.
//! - Wayland cannot place a toplevel: on Wayland the position keys are neither
//!   restored nor written.
//!
//! The pure half (`parse`, `clamp`, `fit`, `fills_display`) needs no window
//! handle and is what the unit tests drive; the rest is a thin Tauri binding.

use std::time::Duration;

use serde_json::Value;

/// Smallest logical window size the app opens at (matches `tauri.conf.json`).
pub const MIN_WIDTH: f64 = 360.0;
pub const MIN_HEIGHT: f64 = 480.0;
/// A window covering this share of the work area on both axes is maximised,
/// not a restored rect (same guard the Python saver used, #558).
pub const FILLS_WIDTH: f64 = 0.92;
pub const FILLS_HEIGHT: f64 = 0.90;
/// A default-sized window that does not fit shrinks to this share of the work
/// area rather than opening with its controls off screen (#558).
pub const FIT_FRACTION: f64 = 0.85;
/// Resize/move writes wait this long after the last event.
pub const DEBOUNCE: Duration = Duration::from_millis(600);

/// An outer window rect in logical pixels.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Rect {
    pub x: f64,
    pub y: f64,
    pub width: f64,
    pub height: f64,
}

/// A display's work area in logical pixels, top-left origin.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Display {
    pub x: f64,
    pub y: f64,
    pub width: f64,
    pub height: f64,
}

/// What `web.window` said: a rect when it has a usable one, and the bit.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Saved {
    pub rect: Option<Rect>,
    pub maximized: bool,
}

impl Saved {
    pub fn is_empty(&self) -> bool {
        self.rect.is_none() && !self.maximized
    }
}

fn number(value: Option<&Value>) -> Option<f64> {
    value
        .and_then(Value::as_f64)
        .filter(|number| number.is_finite())
}

/// Read `web.window` (the object under `web`, not the whole config).
pub fn parse(web_window: &Value) -> Saved {
    let maximized = web_window
        .get("maximized")
        .map(crate::domain::config::truthy)
        .unwrap_or(false);
    let rect = match (
        number(web_window.get("x")),
        number(web_window.get("y")),
        number(web_window.get("width")),
        number(web_window.get("height")),
    ) {
        (Some(x), Some(y), Some(width), Some(height))
            if width >= MIN_WIDTH && height >= MIN_HEIGHT =>
        {
            Some(Rect {
                x,
                y,
                width,
                height,
            })
        }
        _ => None,
    };
    Saved { rect, maximized }
}

fn overlap(rect: &Rect, display: &Display) -> f64 {
    let left = rect.x.max(display.x);
    let right = (rect.x + rect.width).min(display.x + display.width);
    let top = rect.y.max(display.y);
    let bottom = (rect.y + rect.height).min(display.y + display.height);
    if right <= left || bottom <= top {
        return 0.0;
    }
    (right - left) * (bottom - top)
}

/// The display a rect belongs on: the one it overlaps most, else the first
/// (the primary).
fn display_for(rect: &Rect, displays: &[Display]) -> Option<Display> {
    let first = displays.first()?;
    let mut chosen = *first;
    let mut best = 0.0;
    for display in displays {
        let shared = overlap(rect, display);
        if shared > best {
            best = shared;
            chosen = *display;
        }
    }
    Some(chosen)
}

fn clamp_axis(value: f64, low: f64, high: f64) -> f64 {
    if high < low {
        low
    } else {
        value.max(low).min(high)
    }
}

/// Clamp a saved rect onto the displays: shrink it to fit the display it
/// belongs on and move it fully inside that display's work area.
pub fn clamp(rect: &Rect, displays: &[Display]) -> Rect {
    let width = rect.width.max(MIN_WIDTH);
    let height = rect.height.max(MIN_HEIGHT);
    let Some(display) = display_for(rect, displays) else {
        return Rect {
            width,
            height,
            ..*rect
        };
    };
    let width = width.min(display.width);
    let height = height.min(display.height);
    Rect {
        x: clamp_axis(rect.x, display.x, display.x + display.width - width),
        y: clamp_axis(rect.y, display.y, display.y + display.height - height),
        width,
        height,
    }
}

/// A window with no saved rect: keep the configured rect when it fits, or
/// shrink to `FIT_FRACTION` of the work area and centre it there (#558).
/// Only shrinks: a window whose width already fits keeps its width even when
/// the height overflows (the first-run window is 1100 wide on a 1366 screen).
pub fn fit(rect: &Rect, displays: &[Display]) -> Rect {
    let Some(display) = display_for(rect, displays) else {
        return *rect;
    };
    if rect.width <= display.width && rect.height <= display.height {
        return *rect;
    }
    let limit_w = (display.width * FIT_FRACTION)
        .max(MIN_WIDTH)
        .min(display.width);
    let limit_h = (display.height * FIT_FRACTION)
        .max(MIN_HEIGHT)
        .min(display.height);
    let width = rect.width.min(limit_w);
    let height = rect.height.min(limit_h);
    Rect {
        x: display.x + (display.width - width) / 2.0,
        y: display.y + (display.height - height) / 2.0,
        width,
        height,
    }
}

/// Whether an outer rect is a maximised window's: it covers the work area.
pub fn fills_display(rect: &Rect, display: &Display) -> bool {
    rect.width >= display.width * FILLS_WIDTH && rect.height >= display.height * FILLS_HEIGHT
}

/// Whether this session is Wayland, where a toplevel's position is the
/// compositor's to choose.
pub fn is_wayland() -> bool {
    if std::env::var("XDG_SESSION_TYPE")
        .map(|value| value.eq_ignore_ascii_case("wayland"))
        .unwrap_or(false)
    {
        return true;
    }
    std::env::var_os("WAYLAND_DISPLAY").is_some()
}

// ------------------------------------------------------------ Tauri side ---

#[cfg(desktop)]
mod desktop {
    use super::*;
    use std::sync::atomic::{AtomicBool, Ordering};
    use std::time::Instant;
    use tauri::{AppHandle, Manager, PhysicalSize, WebviewWindow};

    /// What the saver last wrote, so an unchanged rect is not rewritten.
    type Written = (Option<f64>, Option<f64>, Option<f64>, Option<f64>, bool);

    /// Set while a boot-time maximize is still settling: the moment between
    /// "restored at 1000x640" and "maximized" must not write the restored rect
    /// back as a plain window (its position can still be the maximized one).
    static HOLD_WRITES: AtomicBool = AtomicBool::new(false);

    fn logical(rect: &tauri::PhysicalRect<i32, u32>, scale: f64) -> Display {
        let scale = if scale > 0.0 { scale } else { 1.0 };
        Display {
            x: rect.position.x as f64 / scale,
            y: rect.position.y as f64 / scale,
            width: rect.size.width as f64 / scale,
            height: rect.size.height as f64 / scale,
        }
    }

    fn display_of(monitor: &tauri::Monitor) -> Display {
        let scale = monitor.scale_factor();
        let scale = if scale > 0.0 { scale } else { 1.0 };
        let area = monitor.work_area();
        // Some platforms report an empty work area; the monitor bounds are
        // still a truthful limit.
        if area.size.width == 0 || area.size.height == 0 {
            return Display {
                x: monitor.position().x as f64 / scale,
                y: monitor.position().y as f64 / scale,
                width: monitor.size().width as f64 / scale,
                height: monitor.size().height as f64 / scale,
            };
        }
        logical(area, scale)
    }

    /// Every display's work area, primary first.
    pub fn displays(window: &WebviewWindow) -> Vec<Display> {
        let mut out: Vec<Display> = Vec::new();
        let mut push = |display: Display| {
            if !out
                .iter()
                .any(|seen| (seen.x - display.x).abs() < 1.0 && (seen.y - display.y).abs() < 1.0)
            {
                out.push(display);
            }
        };
        if let Ok(Some(primary)) = window.primary_monitor() {
            push(display_of(&primary));
        }
        if let Ok(monitors) = window.available_monitors() {
            for monitor in monitors {
                push(display_of(&monitor));
            }
        }
        out
    }

    fn outer_logical(window: &WebviewWindow) -> Option<Rect> {
        let scale = window.scale_factor().ok().filter(|value| *value > 0.0)?;
        let position = window.outer_position().ok()?;
        let size = window.outer_size().ok()?;
        if size.width == 0 || size.height == 0 {
            return None;
        }
        Some(Rect {
            x: position.x as f64 / scale,
            y: position.y as f64 / scale,
            width: size.width as f64 / scale,
            height: size.height as f64 / scale,
        })
    }

    /// Size the window so its **outer** rect lands on `want_w` x `want_h`
    /// physical pixels.  `set_size` sizes the inner client area, so the live
    /// frame (invisible on a frameless Windows window too) is measured and
    /// subtracted; a background check corrects once the compositor has settled.
    pub fn size_to_outer(window: &WebviewWindow, want_w: u32, want_h: u32) {
        let apply = move |window: &WebviewWindow| -> bool {
            let (Ok(inner), Ok(outer)) = (window.inner_size(), window.outer_size()) else {
                return false;
            };
            if outer.width == want_w && outer.height == want_h {
                return true;
            }
            let frame_w = outer.width.saturating_sub(inner.width);
            let frame_h = outer.height.saturating_sub(inner.height);
            let ask_w = want_w.saturating_sub(frame_w).max(1);
            let ask_h = want_h.saturating_sub(frame_h).max(1);
            if inner.width == ask_w && inner.height == ask_h {
                // The request is queued; wait for it rather than ask again.
                return false;
            }
            let _ = window.set_size(PhysicalSize::new(ask_w, ask_h));
            false
        };
        if apply(window) {
            return;
        }
        let window = window.clone();
        std::thread::spawn(move || {
            for _ in 0..10 {
                std::thread::sleep(Duration::from_millis(60));
                if apply(&window) {
                    return;
                }
            }
            println!(
                "rommarcade: window geometry did not settle on {}x{}",
                want_w, want_h
            );
        });
    }

    /// Apply the saved geometry after the window exists (call before showing
    /// it when the window was created hidden).
    pub fn restore(window: &WebviewWindow, saved: &Saved) {
        let displays = displays(window);
        let target = match saved.rect {
            Some(rect) => Some(clamp(&rect, &displays)),
            None => {
                // Maximised with no restored rect: keep the configured size
                // unless it does not fit this display (#558).
                outer_logical(window).map(|rect| fit(&rect, &displays))
            }
        };
        let some_display = !displays.is_empty();
        if let Some(rect) = target {
            let scale = window
                .scale_factor()
                .ok()
                .filter(|value| *value > 0.0)
                .unwrap_or(1.0);
            if some_display && !is_wayland() && saved.rect.is_some() {
                let _ = window.set_position(tauri::LogicalPosition::new(rect.x, rect.y));
            }
            let want_w = (rect.width * scale).round().max(1.0) as u32;
            let want_h = (rect.height * scale).round().max(1.0) as u32;
            size_to_outer(window, want_w, want_h);
            if saved.rect.is_some() {
                println!(
                    "rommarcade: window geometry {}x{} at {},{}",
                    rect.width, rect.height, rect.x, rect.y
                );
            }
        }
    }

    /// Maximise a window that was restored from `maximized: true`.
    ///
    /// A request sent before the window is mapped is ignored on GTK, so this
    /// waits until the main loop has shown it and retries until the window
    /// reports maximised.  Writes are held meanwhile (see `HOLD_WRITES`), then
    /// one more observation runs so the maximised bit is persisted.
    pub fn maximize_after_map(window: WebviewWindow) {
        HOLD_WRITES.store(true, Ordering::Release);
        std::thread::spawn(move || {
            for _ in 0..4 {
                std::thread::sleep(Duration::from_millis(300));
                if let Err(error) = window.maximize() {
                    println!("rommarcade: could not maximize the window: {error}");
                    break;
                }
                std::thread::sleep(Duration::from_millis(250));
                if window.is_maximized().unwrap_or(false) {
                    break;
                }
            }
            HOLD_WRITES.store(false, Ordering::Release);
            changed(window.app_handle());
        });
    }

    /// What the saver writes: `(x, y, width, height, maximized)`; `None` for a
    /// key that stays as stored.
    pub fn observe(window: &WebviewWindow) -> Option<Written> {
        if window.is_minimized().unwrap_or(false) {
            return None;
        }
        let rect = outer_logical(window)?;
        let maximized = window.is_maximized().unwrap_or(false);
        let fills = window
            .current_monitor()
            .ok()
            .flatten()
            .map(|monitor| fills_display(&rect, &display_of(&monitor)))
            .unwrap_or(false);
        if maximized || fills {
            // Keep the restored rect: a maximised window's size is the work
            // area, and storing that would reopen at screen size.
            return Some((None, None, None, None, true));
        }
        let wayland = is_wayland();
        Some((
            (!wayland).then_some(rect.x),
            (!wayland).then_some(rect.y),
            Some(rect.width),
            Some(rect.height),
            false,
        ))
    }

    fn persist(app: &AppHandle) {
        if HOLD_WRITES.load(Ordering::Acquire) {
            return;
        }
        let Some(window) = app.get_webview_window("main") else {
            return;
        };
        let Some(saver) = app.try_state::<Saver>() else {
            return;
        };
        let Some(observed) = observe(&window) else {
            return;
        };
        if saver
            .written
            .lock()
            .unwrap_or_else(|error| error.into_inner())
            .as_ref()
            == Some(&observed)
        {
            return;
        }
        let core = app.state::<std::sync::Arc<crate::commands::core::CoreState>>();
        match core
            .status
            .config()
            .set_window_geometry(observed.0, observed.1, observed.2, observed.3, observed.4)
        {
            Ok(()) => {
                *saver
                    .written
                    .lock()
                    .unwrap_or_else(|error| error.into_inner()) = Some(observed);
            }
            Err(error) => println!("rommarcade: could not save the window geometry: {error}"),
        }
    }

    /// The debounce thread and the last written rect.
    pub struct Saver {
        state: std::sync::Arc<(std::sync::Mutex<SaverState>, std::sync::Condvar)>,
        written: std::sync::Mutex<Option<Written>>,
    }

    #[derive(Default)]
    struct SaverState {
        pending: bool,
        deadline: Option<Instant>,
        stopped: bool,
    }

    impl Saver {
        pub fn start(app: &AppHandle) -> Self {
            let state = std::sync::Arc::new((
                std::sync::Mutex::new(SaverState::default()),
                std::sync::Condvar::new(),
            ));
            let saver = Saver {
                state: state.clone(),
                written: std::sync::Mutex::new(None),
            };
            let handle = app.clone();
            std::thread::spawn(move || loop {
                let (lock, condvar) = &*state;
                {
                    let mut guard = lock.lock().unwrap_or_else(|error| error.into_inner());
                    loop {
                        if guard.stopped {
                            return;
                        }
                        match guard.deadline {
                            None => {
                                guard = condvar
                                    .wait(guard)
                                    .unwrap_or_else(|error| error.into_inner())
                            }
                            Some(deadline) => {
                                let now = Instant::now();
                                if now >= deadline {
                                    guard.deadline = None;
                                    guard.pending = false;
                                    break;
                                }
                                let (next, _) = condvar
                                    .wait_timeout(guard, deadline - now)
                                    .unwrap_or_else(|error| error.into_inner());
                                guard = next;
                            }
                        }
                    }
                }
                persist(&handle);
            });
            saver
        }

        fn note(&self) {
            let (lock, condvar) = &*self.state;
            let mut guard = lock.lock().unwrap_or_else(|error| error.into_inner());
            guard.pending = true;
            guard.deadline = Some(Instant::now() + DEBOUNCE);
            condvar.notify_all();
        }

        fn take_pending(&self) -> bool {
            let (lock, condvar) = &*self.state;
            let mut guard = lock.lock().unwrap_or_else(|error| error.into_inner());
            let pending = guard.pending;
            guard.pending = false;
            guard.deadline = None;
            condvar.notify_all();
            pending
        }
    }

    pub fn changed(app: &AppHandle) {
        if let Some(saver) = app.try_state::<Saver>() {
            saver.note();
        }
    }

    /// Write a pending change now: Close-to-tray and Quit do not wait out the
    /// debounce.  A window that has not moved since the last write writes
    /// nothing.
    pub fn flush(app: &AppHandle) {
        let Some(saver) = app.try_state::<Saver>() else {
            return;
        };
        if !saver.take_pending() {
            return;
        }
        persist(app);
    }

    /// Fit the configured window to its display once the compositor has
    /// reported a real size (#558): GTK has no outer size until the window is
    /// mapped, so the first frames are the configured 1100x780.
    pub fn fit_default(window: WebviewWindow) {
        std::thread::spawn(move || {
            for _ in 0..15 {
                std::thread::sleep(Duration::from_millis(80));
                if outer_logical(&window).is_none() {
                    continue;
                }
                fit_now(&window);
                return;
            }
        });
    }

    /// Shrink a configured window to fit the display instead of opening with
    /// its controls off screen (#558, and the first-run window is the one with
    /// no titlebar to drag back).
    fn fit_now(window: &WebviewWindow) {
        let displays = displays(window);
        let Some(rect) = outer_logical(window) else {
            return;
        };
        let fitted = fit(&rect, &displays);
        if fitted == rect {
            return;
        }
        let scale = window
            .scale_factor()
            .ok()
            .filter(|value| *value > 0.0)
            .unwrap_or(1.0);
        if !is_wayland() {
            let _ = window.set_position(tauri::LogicalPosition::new(fitted.x, fitted.y));
        }
        size_to_outer(
            window,
            (fitted.width * scale).round().max(1.0) as u32,
            (fitted.height * scale).round().max(1.0) as u32,
        );
        println!(
            "rommarcade: window did not fit this display; opened at {}x{}",
            fitted.width, fitted.height
        );
    }
}

#[cfg(desktop)]
pub use desktop::{
    changed, fit_default, flush, maximize_after_map, observe, restore, size_to_outer, Saver,
};

/// Mobile builds have no movable window; the calls in `lib.rs` stay uniform.
#[cfg(not(desktop))]
pub fn changed(_app: &tauri::AppHandle) {}
#[cfg(not(desktop))]
pub fn flush(_app: &tauri::AppHandle) {}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn display(x: f64, y: f64, width: f64, height: f64) -> Display {
        Display {
            x,
            y,
            width,
            height,
        }
    }

    #[test]
    fn parse_reads_a_usable_rect_and_the_maximized_bit() {
        let saved =
            parse(&json!({"x": 40, "y": 40, "width": 960, "height": 700, "maximized": false}));
        assert_eq!(
            saved.rect,
            Some(Rect {
                x: 40.0,
                y: 40.0,
                width: 960.0,
                height: 700.0
            })
        );
        assert!(!saved.maximized);

        let maximized = parse(&json!({"maximized": true}));
        assert_eq!(maximized.rect, None);
        assert!(maximized.maximized);
        assert!(!maximized.is_empty());

        // Missing or too-small values are not a rect to restore.
        assert_eq!(parse(&json!({})).rect, None);
        assert_eq!(parse(&json!({"x": 1, "y": 2, "width": 100})).rect, None);
        assert_eq!(
            parse(&json!({"x": 0, "y": 0, "width": 0, "height": 700})).rect,
            None
        );
        assert_eq!(parse(&Value::Null).rect, None);
        assert!(parse(&json!({})).is_empty());
    }

    #[test]
    fn an_on_screen_rect_is_left_exactly_where_it_was() {
        let screens = [display(0.0, 0.0, 1280.0, 800.0)];
        let rect = Rect {
            x: 40.0,
            y: 40.0,
            width: 960.0,
            height: 700.0,
        };
        assert_eq!(clamp(&rect, &screens), rect);
    }

    #[test]
    fn an_off_screen_rect_is_pulled_into_the_work_area() {
        let screens = [display(0.0, 0.0, 1280.0, 760.0)];
        // Hangs off the right and bottom edges.
        let rect = Rect {
            x: 1000.0,
            y: 500.0,
            width: 900.0,
            height: 620.0,
        };
        let clamped = clamp(&rect, &screens);
        assert_eq!(clamped.x, 380.0);
        assert_eq!(clamped.y, 140.0);
        assert_eq!((clamped.width, clamped.height), (900.0, 620.0));

        // Left of the screen (a monitor that is gone).
        let gone = Rect {
            x: -900.0,
            y: -200.0,
            width: 900.0,
            height: 620.0,
        };
        let clamped = clamp(&gone, &screens);
        assert_eq!((clamped.x, clamped.y), (0.0, 0.0));
    }

    #[test]
    fn a_rect_bigger_than_the_display_shrinks_to_the_display() {
        let screens = [display(0.0, 0.0, 1280.0, 760.0)];
        let rect = Rect {
            x: 0.0,
            y: 0.0,
            width: 1600.0,
            height: 900.0,
        };
        let clamped = clamp(&rect, &screens);
        assert_eq!((clamped.width, clamped.height), (1280.0, 760.0));
        assert_eq!((clamped.x, clamped.y), (0.0, 0.0));
    }

    #[test]
    fn a_rect_on_a_second_monitor_keeps_that_monitor() {
        // A secondary display left of the primary at negative x.
        let screens = [
            display(0.0, 0.0, 1280.0, 800.0),
            display(-1920.0, 0.0, 1920.0, 1080.0),
        ];
        let rect = Rect {
            x: -1900.0,
            y: 20.0,
            width: 1088.0,
            height: 640.0,
        };
        assert_eq!(clamp(&rect, &screens), rect);

        // Hanging off its left edge moves it right, not onto the primary.
        let stray = Rect {
            x: -2000.0,
            y: 20.0,
            width: 1088.0,
            height: 640.0,
        };
        let clamped = clamp(&stray, &screens);
        assert_eq!(clamped.x, -1920.0);
        assert_eq!(clamped.y, 20.0);
    }

    #[test]
    fn a_rect_on_no_display_lands_on_the_primary() {
        let screens = [
            display(0.0, 0.0, 1280.0, 800.0),
            display(1280.0, 0.0, 1920.0, 1080.0),
        ];
        let lost = Rect {
            x: 5000.0,
            y: 5000.0,
            width: 960.0,
            height: 700.0,
        };
        let clamped = clamp(&lost, &screens);
        assert_eq!(
            clamped,
            Rect {
                x: 320.0,
                y: 100.0,
                width: 960.0,
                height: 700.0
            }
        );
    }

    #[test]
    fn clamp_never_shrinks_a_saved_rect_launch_after_launch() {
        // #562: saved outer size must round-trip 1088 -> 1088 -> 1088.
        let screens = [display(0.0, 0.0, 1920.0, 1040.0)];
        let mut saved =
            json!({"x": 120, "y": 90, "width": 1088, "height": 640, "maximized": false});
        let mut seen = Vec::new();
        for _ in 0..3 {
            let parsed = parse(&saved);
            let rect = clamp(&parsed.rect.unwrap(), &screens);
            seen.push((rect.width, rect.height, rect.x, rect.y));
            saved = json!({"x": rect.x, "y": rect.y, "width": rect.width, "height": rect.height, "maximized": false});
        }
        assert_eq!(seen, vec![(1088.0, 640.0, 120.0, 90.0); 3]);
    }

    #[test]
    fn a_maximized_window_is_recognised_by_the_work_area() {
        let work = display(0.0, 0.0, 1280.0, 760.0);
        assert!(fills_display(
            &Rect {
                x: 0.0,
                y: 0.0,
                width: 1280.0,
                height: 760.0
            },
            &work
        ));
        // 85% of the display is not a maximized window (#558's margin).
        assert!(!fills_display(
            &Rect {
                x: 96.0,
                y: 57.0,
                width: 1088.0,
                height: 646.0
            },
            &work
        ));
        assert!(!fills_display(
            &Rect {
                x: 0.0,
                y: 0.0,
                width: 1280.0,
                height: 500.0
            },
            &work
        ));
    }

    #[test]
    fn a_default_that_does_not_fit_shrinks_centred_on_its_display() {
        let screens = [display(0.0, 0.0, 1280.0, 800.0)];
        // 1280x800 config plus the invisible frame: 1296x809 is wider than the screen.
        let oversized = Rect {
            x: 0.0,
            y: 0.0,
            width: 1296.0,
            height: 809.0,
        };
        let fitted = fit(&oversized, &screens);
        assert_eq!((fitted.width, fitted.height), (1088.0, 680.0));
        assert_eq!((fitted.x, fitted.y), (96.0, 60.0));
        // First-run (1100x780 on a 1366x728 work area): only the height
        // overflows, so the width stays 1100 and only the height shrinks.
        let first_run = Rect {
            x: 100.0,
            y: 0.0,
            width: 1100.0,
            height: 780.0,
        };
        let laptop = [display(0.0, 0.0, 1366.0, 728.0)];
        let fitted = fit(&first_run, &laptop);
        assert_eq!(fitted.width, 1100.0);
        assert!((fitted.height - 618.8).abs() < 0.001);
        assert!(fitted.x >= 0.0 && fitted.x + fitted.width <= 1366.0);
        assert!(fitted.y >= 0.0 && fitted.y + fitted.height <= 728.0);
        // A rect that fits is untouched.
        let fits = Rect {
            x: 320.0,
            y: 140.0,
            width: 1280.0,
            height: 760.0,
        };
        assert_eq!(fit(&fits, &screens), fits);
    }

    #[test]
    fn saving_a_maximized_window_keeps_the_restored_rect() {
        // observe() maps a maximized/filled rect to (None, None, None, None, true):
        // the config setter leaves x/y/width/height alone for those Nones.
        let screens = [display(0.0, 0.0, 1280.0, 760.0)];
        let maximized_rect = Rect {
            x: 0.0,
            y: 0.0,
            width: 1280.0,
            height: 760.0,
        };
        assert!(fills_display(&maximized_rect, &screens[0]));
        let restored = Rect {
            x: 120.0,
            y: 90.0,
            width: 1088.0,
            height: 640.0,
        };
        assert!(!fills_display(&restored, &screens[0]));
    }
}
