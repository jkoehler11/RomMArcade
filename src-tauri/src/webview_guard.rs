//! Recovery when the webview's renderer process exits (#507).
//!
//! A dead `WebKitWebProcess` leaves the window painted on its last frame
//! while the sidecar keeps answering, so the app looks hung with no reload,
//! no dialog and no way back.  WebKitGTK reports the exit through
//! `web-process-terminated`; this guard loads the webview again at the route
//! it was on.  A renderer that keeps dying inside [`CRASH_WINDOW`] is
//! retried up to [`MAX_RECOVERIES`] times; after that the guard gives up
//! with a sentence and lets the shell close the window.
//!
//! The decision logic (`Guard`) is platform-independent and unit tested on
//! every OS.  Linux and Windows each have their own wiring to it.

use std::time::{Duration, Instant};

/// Renderer failures further apart than this do not count toward the cap.
pub const CRASH_WINDOW: Duration = Duration::from_secs(60);
/// Reloads allowed inside [`CRASH_WINDOW`] before the guard gives up.
pub const MAX_RECOVERIES: usize = 2;
/// A reload that has not finished loading by then counts as failed.
pub const RELOAD_DEADLINE: Duration = Duration::from_secs(20);

/// What the shell should do after a renderer termination.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Action {
    /// Load `url` in the existing webview; `attempt` is 1-based within the
    /// crash window.
    Reload { url: String, attempt: usize },
    /// Stop recovering: show `sentence`, then close the shell.
    GiveUp { sentence: String },
}

#[derive(Debug)]
struct Pending {
    generation: u64,
    started: Instant,
}

/// Recovery state machine.  Time is passed in so tests drive it without
/// sleeping.
#[derive(Debug)]
pub struct Guard {
    failures: Vec<Instant>,
    pending: Option<Pending>,
    route: Option<String>,
    window: Duration,
    max_recoveries: usize,
    reload_deadline: Duration,
    generation: u64,
}

impl Default for Guard {
    fn default() -> Self {
        Self::new()
    }
}

impl Guard {
    pub fn new() -> Self {
        Self::with_limits(CRASH_WINDOW, MAX_RECOVERIES, RELOAD_DEADLINE)
    }

    pub fn with_limits(window: Duration, max_recoveries: usize, reload_deadline: Duration) -> Self {
        Self {
            failures: Vec::new(),
            pending: None,
            route: None,
            window,
            max_recoveries,
            reload_deadline,
            generation: 0,
        }
    }

    pub fn route(&self) -> Option<&str> {
        self.route.as_deref()
    }

    /// Failures currently counted inside the crash window.
    pub fn terminations(&self) -> usize {
        self.failures.len()
    }

    /// Time since the oldest failure still inside the crash window.
    pub fn span(&self, now: Instant) -> Duration {
        self.failures
            .first()
            .map(|first| now.saturating_duration_since(*first))
            .unwrap_or_default()
    }

    /// Generation of the scheduled reload timer; a stale timer from an
    /// earlier reload compares unequal and is ignored.
    pub fn reload_generation(&self) -> u64 {
        self.generation
    }

    /// Remember the route the webview is on so a reload lands where the
    /// user was.  Blank and `about:` documents are not routes.
    pub fn remember_route(&mut self, url: &str) {
        let url = url.trim();
        if usable_route(url) {
            self.route = Some(url.to_string());
        }
    }

    /// Handle a renderer termination reported at `now`.  `current_url` is
    /// read off the webview at the moment it died; when that is unusable the
    /// remembered route wins, and `fallback_url` (the embedded bundle URL)
    /// is the last resort.
    pub fn terminated(
        &mut self,
        now: Instant,
        reason: &str,
        current_url: Option<&str>,
        fallback_url: &str,
    ) -> Action {
        if let Some(url) = current_url.map(str::trim).filter(|url| usable_route(url)) {
            self.route = Some(url.to_string());
        }
        self.fail(now, reason, fallback_url)
    }

    /// Record that the webview finished loading a page.  Returns how long
    /// the pending reload took, when one was waiting.
    pub fn load_finished(&mut self, now: Instant) -> Option<Duration> {
        self.pending
            .take()
            .map(|pending| now.saturating_duration_since(pending.started))
    }

    /// The reload timer for `generation` fired.  A reload that never
    /// finished counts as a failure of its own.
    pub fn check_reload_timeout(
        &mut self,
        generation: u64,
        now: Instant,
        fallback_url: &str,
    ) -> Option<Action> {
        let pending = self.pending.as_ref()?;
        if pending.generation != generation {
            return None;
        }
        let reason = format!(
            "the reload did not finish within {}s",
            self.reload_deadline.as_secs()
        );
        Some(self.fail(now, &reason, fallback_url))
    }

    fn fail(&mut self, now: Instant, reason: &str, fallback_url: &str) -> Action {
        // A pending reload that was still running when this failure arrived
        // is superseded, not counted twice.
        self.pending = None;
        self.failures
            .retain(|when| now.saturating_duration_since(*when) <= self.window);
        self.failures.push(now);
        let count = self.failures.len();
        let span = now.saturating_duration_since(self.failures[0]);
        if count > self.max_recoveries {
            return Action::GiveUp {
                sentence: give_up_sentence(count, span, reason),
            };
        }
        let url = self
            .route
            .clone()
            .unwrap_or_else(|| fallback_url.to_string());
        self.generation += 1;
        self.pending = Some(Pending {
            generation: self.generation,
            started: now,
        });
        Action::Reload {
            url,
            attempt: count,
        }
    }
}

/// A reloadable document URL: something with a scheme, not a blank page the
/// web process reports while it is coming up or going down.
fn usable_route(url: &str) -> bool {
    !url.is_empty() && !url.starts_with("about:") && url.contains("://")
}

fn give_up_sentence(count: usize, span: Duration, reason: &str) -> String {
    let seconds = span.as_secs().max(1);
    format!(
        "RomMArcade closed because its page renderer stopped {count} times in {seconds}s ({reason}). Reopen RomMArcade to continue."
    )
}

/// Wire the guard to the main window on Linux, where the GTK `WebView`
/// exposes `web-process-terminated` and the live `uri` property.
#[cfg(target_os = "linux")]
pub fn install(app: &tauri::AppHandle) {
    use std::sync::{Arc, Mutex, MutexGuard};
    use tauri::Manager;
    use webkit2gtk::{LoadEvent, WebViewExt};

    fn lock(guard: &Arc<Mutex<Guard>>) -> MutexGuard<'_, Guard> {
        guard
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    let Some(window) = app.get_webview_window("main") else {
        eprintln!("rommarcade: web process guard skipped: no main window");
        return;
    };
    let fallback = window
        .url()
        .map(|url| url.to_string())
        .unwrap_or_else(|_| "tauri://localhost/".to_string());
    let app = app.clone();
    let wired = window.with_webview(move |platform| {
        let webview = platform.inner();
        let guard = Arc::new(Mutex::new(Guard::new()));
        if let Some(uri) = webview.uri() {
            lock(&guard).remember_route(&uri);
        }
        println!("rommarcade: web process guard armed (fallback {fallback})");

        // The live route, including hash changes, so a reload restores it.
        let route_guard = Arc::clone(&guard);
        webview.connect_uri_notify(move |view| {
            if let Some(uri) = view.uri() {
                lock(&route_guard).remember_route(&uri);
            }
        });

        // A finished load is the proof the reloaded renderer came back.
        let load_guard = Arc::clone(&guard);
        webview.connect_load_changed(move |view, event| {
            if !matches!(event, LoadEvent::Finished) {
                return;
            }
            let elapsed = lock(&load_guard).load_finished(Instant::now());
            if let Some(elapsed) = elapsed {
                println!(
                    "rommarcade: web process reload finished in {}ms (uri {})",
                    elapsed.as_millis(),
                    view.uri().map(|uri| uri.to_string()).unwrap_or_default()
                );
            }
        });

        let crash_guard = Arc::clone(&guard);
        let crash_app = app.clone();
        let crash_fallback = fallback.clone();
        let crash_view = webview.clone();
        webview.connect_web_process_terminated(move |view, reason| {
            let now = Instant::now();
            let label = termination_label(reason);
            let current = view.uri().map(|uri| uri.to_string());
            let (action, count, span) = {
                let mut guard = lock(&crash_guard);
                let action =
                    guard.terminated(now, &label, current.as_deref(), &crash_fallback);
                let count = guard.terminations();
                let span = guard.span(now);
                (action, count, span)
            };
            println!(
                "rommarcade: web process terminated reason={label} uri={} terminations={count} span={}ms",
                current.as_deref().unwrap_or("-"),
                span.as_millis()
            );
            apply_action(
                action,
                &crash_app,
                &crash_view,
                &crash_guard,
                &crash_fallback,
            );
        });
    });
    if let Err(error) = wired {
        eprintln!("rommarcade: could not arm the web process guard: {error}");
    }
}

#[cfg(target_os = "linux")]
fn termination_label(reason: webkit2gtk::WebProcessTerminationReason) -> String {
    use webkit2gtk::WebProcessTerminationReason;
    match reason {
        WebProcessTerminationReason::Crashed => "crashed".to_string(),
        WebProcessTerminationReason::ExceededMemoryLimit => "exceeded the memory limit".to_string(),
        WebProcessTerminationReason::TerminatedByApi => "terminated by the API".to_string(),
        other => format!("terminated ({other:?})"),
    }
}

#[cfg(target_os = "linux")]
fn apply_action(
    action: Action,
    app: &tauri::AppHandle,
    webview: &webkit2gtk::WebView,
    guard: &std::sync::Arc<std::sync::Mutex<Guard>>,
    fallback: &str,
) {
    use webkit2gtk::WebViewExt;
    match action {
        Action::Reload { url, attempt } => {
            println!("rommarcade: reloading webview attempt={attempt} url={url}");
            let view = webview.clone();
            gtk::glib::idle_add_local_once(move || {
                view.load_uri(&url);
            });
            let generation = guard
                .lock()
                .unwrap_or_else(|poisoned| poisoned.into_inner())
                .reload_generation();
            let timer_guard = std::sync::Arc::clone(guard);
            let timer_app = app.clone();
            let timer_view = webview.clone();
            let timer_fallback = fallback.to_string();
            gtk::glib::timeout_add_local_once(RELOAD_DEADLINE, move || {
                let outcome = timer_guard
                    .lock()
                    .unwrap_or_else(|poisoned| poisoned.into_inner())
                    .check_reload_timeout(generation, Instant::now(), &timer_fallback);
                if let Some(next) = outcome {
                    println!("rommarcade: web process reload did not finish loading");
                    apply_action(next, &timer_app, &timer_view, &timer_guard, &timer_fallback);
                }
            });
        }
        Action::GiveUp { sentence } => {
            eprintln!("rommarcade: {sentence}");
            let app = app.clone();
            gtk::glib::idle_add_local_once(move || {
                use gtk::prelude::*;
                let dialog = gtk::MessageDialog::new(
                    None::<&gtk::Window>,
                    gtk::DialogFlags::MODAL,
                    gtk::MessageType::Error,
                    gtk::ButtonsType::Close,
                    &sentence,
                );
                dialog.set_title("RomMArcade");
                dialog.set_position(gtk::WindowPosition::Center);
                let app = app.clone();
                dialog.connect_response(move |dialog, _| {
                    dialog.close();
                    app.exit(0);
                });
                dialog.show_all();
            });
        }
    }
}

/// The same guard on WebView2, through `ProcessFailed`.  Every handler runs on
/// the window's thread.
#[cfg(windows)]
pub fn install(app: &tauri::AppHandle) {
    use std::sync::{Arc, Mutex};
    use tauri::Manager;

    let Some(window) = app.get_webview_window("main") else {
        eprintln!("rommarcade: web process guard skipped: no main window");
        return;
    };
    let fallback = window
        .url()
        .map(|url| url.to_string())
        .unwrap_or_else(|_| "http://tauri.localhost/".to_string());
    let app = app.clone();
    let guard = Arc::new(Mutex::new(Guard::new()));
    let wired = window.with_webview(move |platform| {
        match windows_hooks::arm(&platform, &app, &guard, &fallback) {
            Ok(()) => println!("rommarcade: web process guard armed (fallback {fallback})"),
            Err(error) => eprintln!("rommarcade: could not arm the web process guard: {error}"),
        }
    });
    if let Err(error) = wired {
        eprintln!("rommarcade: could not arm the web process guard: {error}");
    }
}

#[cfg(windows)]
mod windows_hooks {
    use std::sync::{Arc, Mutex, MutexGuard, PoisonError};
    use std::time::Instant;

    use tauri::webview::PlatformWebview;
    use tauri::{AppHandle, Manager};
    use webview2_com::Microsoft::Web::WebView2::Win32::{
        ICoreWebView2, COREWEBVIEW2_PROCESS_FAILED_KIND,
        COREWEBVIEW2_PROCESS_FAILED_KIND_BROWSER_PROCESS_EXITED,
        COREWEBVIEW2_PROCESS_FAILED_KIND_RENDER_PROCESS_EXITED,
    };
    use webview2_com::{
        take_pwstr, NavigationCompletedEventHandler, ProcessFailedEventHandler,
        SourceChangedEventHandler,
    };
    use windows::core::{Result, HSTRING, PWSTR};
    use windows::Win32::UI::WindowsAndMessaging::{MessageBoxW, MB_ICONERROR, MB_OK};

    use super::{Action, Guard, RELOAD_DEADLINE};

    type Shared = Arc<Mutex<Guard>>;

    fn lock(guard: &Shared) -> MutexGuard<'_, Guard> {
        guard.lock().unwrap_or_else(PoisonError::into_inner)
    }

    /// The live route, hash included.
    fn source(view: &ICoreWebView2) -> Option<String> {
        let mut uri = PWSTR::null();
        unsafe { view.Source(&mut uri) }.ok()?;
        Some(take_pwstr(uri))
    }

    pub fn arm(
        platform: &PlatformWebview,
        app: &AppHandle,
        guard: &Shared,
        fallback: &str,
    ) -> Result<()> {
        let view = unsafe { platform.controller().CoreWebView2() }?;
        let mut token = 0;
        if let Some(uri) = source(&view) {
            lock(guard).remember_route(&uri);
        }

        let routes = guard.clone();
        let changed = SourceChangedEventHandler::create(Box::new(move |view, _| {
            if let Some(uri) = view.as_ref().and_then(source) {
                lock(&routes).remember_route(&uri);
            }
            Ok(())
        }));
        unsafe { view.add_SourceChanged(&changed, &mut token) }?;

        // A dead renderer is replaced by one with an error page, which is a
        // navigation that did not succeed.
        let loads = guard.clone();
        let loaded = NavigationCompletedEventHandler::create(Box::new(move |_, args| {
            let mut worked = Default::default();
            if let Some(args) = args {
                unsafe { args.IsSuccess(&mut worked) }?;
            }
            if worked.as_bool() {
                if let Some(took) = lock(&loads).load_finished(Instant::now()) {
                    println!(
                        "rommarcade: web process reload finished in {}ms",
                        took.as_millis()
                    );
                }
            }
            Ok(())
        }));
        unsafe { view.add_NavigationCompleted(&loaded, &mut token) }?;

        let (app, guard, fallback) = (app.clone(), guard.clone(), fallback.to_string());
        let failed = ProcessFailedEventHandler::create(Box::new(move |view, args| {
            let mut kind = COREWEBVIEW2_PROCESS_FAILED_KIND::default();
            if let Some(args) = args {
                unsafe { args.ProcessFailedKind(&mut kind) }?;
            }
            if kind == COREWEBVIEW2_PROCESS_FAILED_KIND_BROWSER_PROCESS_EXITED {
                // The webview is gone with it, so there is nothing to reload.
                give_up(
                    &app,
                    "RomMArcade closed because WebView2 stopped. Reopen RomMArcade to continue."
                        .to_string(),
                );
                return Ok(());
            }
            if kind != COREWEBVIEW2_PROCESS_FAILED_KIND_RENDER_PROCESS_EXITED {
                // WebView2 starts its helpers again by itself.
                println!("rommarcade: web process failure kind={}", kind.0);
                return Ok(());
            }
            let current = view.as_ref().and_then(source);
            let action =
                lock(&guard).terminated(Instant::now(), "crashed", current.as_deref(), &fallback);
            println!(
                "rommarcade: web process terminated reason=crashed uri={} terminations={}",
                current.as_deref().unwrap_or("-"),
                lock(&guard).terminations()
            );
            apply(action, &app, &guard, &fallback);
            Ok(())
        }));
        unsafe { view.add_ProcessFailed(&failed, &mut token) }
    }

    fn apply(action: Action, app: &AppHandle, guard: &Shared, fallback: &str) {
        let (url, attempt) = match action {
            Action::Reload { url, attempt } => (url, attempt),
            Action::GiveUp { sentence } => return give_up(app, sentence),
        };
        println!("rommarcade: reloading webview attempt={attempt} url={url}");
        if let Some(window) = app.get_webview_window("main") {
            let _ = window.with_webview(move |platform| {
                let load = || -> Result<()> {
                    let view = unsafe { platform.controller().CoreWebView2() }?;
                    // To the address it is at, a navigation could only move
                    // to the hash.
                    if source(&view).as_deref() == Some(url.as_str()) {
                        unsafe { view.Reload() }
                    } else {
                        unsafe { view.Navigate(&HSTRING::from(url.as_str())) }
                    }
                };
                if let Err(error) = load() {
                    eprintln!("rommarcade: the webview did not reload: {error}");
                }
            });
        }
        let generation = lock(guard).reload_generation();
        let (app, guard, fallback) = (app.clone(), guard.clone(), fallback.to_string());
        std::thread::spawn(move || {
            std::thread::sleep(RELOAD_DEADLINE);
            let next = lock(&guard).check_reload_timeout(generation, Instant::now(), &fallback);
            if let Some(next) = next {
                println!("rommarcade: web process reload did not finish loading");
                apply(next, &app, &guard, &fallback);
            }
        });
    }

    /// Say why, then close.  On a thread of its own: the handler that asks
    /// for this must return first.
    fn give_up(app: &AppHandle, sentence: String) {
        eprintln!("rommarcade: {sentence}");
        let app = app.clone();
        std::thread::spawn(move || {
            let (text, title) = (HSTRING::from(sentence), HSTRING::from("RomMArcade"));
            unsafe { MessageBoxW(None, &text, &title, MB_OK | MB_ICONERROR) };
            app.exit(0);
        });
    }
}

/// WKWebView's hook is not wired.
#[cfg(not(any(target_os = "linux", windows)))]
pub fn install(_app: &tauri::AppHandle) {}

#[cfg(test)]
mod tests {
    use super::*;

    const FALLBACK: &str = "tauri://localhost/";

    fn at(
        guard: &mut Guard,
        reason: &str,
        current: Option<&str>,
        base: Instant,
        secs: u64,
    ) -> Action {
        guard.terminated(base + Duration::from_secs(secs), reason, current, FALLBACK)
    }

    #[test]
    fn first_termination_reloads_the_current_url() {
        let base = Instant::now();
        let mut guard = Guard::new();
        let action = at(
            &mut guard,
            "crashed",
            Some("http://127.0.0.1:8790/#/game/12"),
            base,
            0,
        );
        assert_eq!(
            action,
            Action::Reload {
                url: "http://127.0.0.1:8790/#/game/12".to_string(),
                attempt: 1,
            }
        );
        assert_eq!(guard.terminations(), 1);
    }

    #[test]
    fn terminated_without_a_usable_uri_falls_back_to_the_remembered_route() {
        let base = Instant::now();
        let mut guard = Guard::new();
        guard.remember_route("http://127.0.0.1:8790/#/installed");
        let reloaded = at(&mut guard, "crashed", Some("about:blank"), base, 0);
        assert_eq!(
            reloaded,
            Action::Reload {
                url: "http://127.0.0.1:8790/#/installed".to_string(),
                attempt: 1,
            }
        );

        let mut fresh = Guard::new();
        let fallback = at(&mut fresh, "crashed", None, base, 0);
        assert_eq!(
            fallback,
            Action::Reload {
                url: FALLBACK.to_string(),
                attempt: 1,
            }
        );
    }

    #[test]
    fn blank_routes_are_not_remembered() {
        let mut guard = Guard::new();
        guard.remember_route("about:blank");
        guard.remember_route("");
        assert_eq!(guard.route(), None);
        guard.remember_route("tauri://localhost/");
        guard.remember_route("about:srcdoc");
        assert_eq!(guard.route(), Some("tauri://localhost/"));
    }

    #[test]
    fn a_finished_reload_reports_its_duration_and_clears_the_timer() {
        let base = Instant::now();
        let mut guard = Guard::new();
        assert!(at(
            &mut guard,
            "crashed",
            Some("tauri://localhost/#/home"),
            base,
            0
        )
        .eq(&Action::Reload {
            url: "tauri://localhost/#/home".to_string(),
            attempt: 1,
        }));
        let generation = guard.reload_generation();
        let elapsed = guard.load_finished(base + Duration::from_millis(700));
        assert_eq!(elapsed, Some(Duration::from_millis(700)));
        // The timer that was scheduled for this reload must not fail a
        // reload that already finished.
        assert_eq!(
            guard.check_reload_timeout(generation, base + Duration::from_secs(20), FALLBACK),
            None
        );
        assert_eq!(guard.terminations(), 1);
    }

    #[test]
    fn crashes_inside_the_window_escalate_to_the_sentence() {
        let base = Instant::now();
        let mut guard = Guard::new();
        let first = at(
            &mut guard,
            "crashed",
            Some("tauri://localhost/#/a"),
            base,
            0,
        );
        assert!(matches!(first, Action::Reload { attempt: 1, .. }));
        let second = at(
            &mut guard,
            "crashed",
            Some("tauri://localhost/#/b"),
            base,
            3,
        );
        assert_eq!(
            second,
            Action::Reload {
                url: "tauri://localhost/#/b".to_string(),
                attempt: 2,
            }
        );
        let third = at(
            &mut guard,
            "exceeded the memory limit",
            Some("tauri://localhost/#/b"),
            base,
            9,
        );
        match third {
            Action::GiveUp { sentence } => {
                assert!(
                    sentence.contains("page renderer stopped 3 times in 9s"),
                    "{sentence}"
                );
                assert!(sentence.contains("exceeded the memory limit"), "{sentence}");
                assert!(sentence.contains("Reopen RomMArcade"), "{sentence}");
            }
            other => panic!("expected GiveUp, got {other:?}"),
        }
        assert_eq!(guard.terminations(), 3);
    }

    #[test]
    fn crashes_outside_the_window_do_not_accumulate() {
        let base = Instant::now();
        let mut guard = Guard::new();
        assert!(matches!(
            at(&mut guard, "crashed", None, base, 0),
            Action::Reload { attempt: 1, .. }
        ));
        guard.load_finished(base + Duration::from_secs(1));
        assert!(matches!(
            at(&mut guard, "crashed", None, base, 2),
            Action::Reload { attempt: 2, .. }
        ));
        guard.load_finished(base + Duration::from_secs(3));
        // Once both earlier crashes are older than the window they expire.
        let later = at(&mut guard, "crashed", None, base, 70);
        assert_eq!(
            later,
            Action::Reload {
                url: FALLBACK.to_string(),
                attempt: 1,
            }
        );
    }

    #[test]
    fn a_reload_that_never_finishes_escalates_and_then_gives_up() {
        let base = Instant::now();
        let mut guard = Guard::new();
        assert!(matches!(
            at(&mut guard, "crashed", None, base, 0),
            Action::Reload { attempt: 1, .. }
        ));
        let first_generation = guard.reload_generation();
        let timed_out = guard
            .check_reload_timeout(first_generation, base + Duration::from_secs(20), FALLBACK)
            .expect("timeout should fail the reload");
        assert!(
            matches!(timed_out, Action::Reload { attempt: 2, .. }),
            "{timed_out:?}"
        );
        let second_generation = guard.reload_generation();
        assert_ne!(second_generation, first_generation);

        // A stale timer from the first reload is ignored.
        assert_eq!(
            guard.check_reload_timeout(first_generation, base + Duration::from_secs(21), FALLBACK),
            None
        );

        let gave_up = guard
            .check_reload_timeout(second_generation, base + Duration::from_secs(40), FALLBACK)
            .expect("second timeout should give up");
        match gave_up {
            Action::GiveUp { sentence } => {
                assert!(sentence.contains("stopped 3 times in 40s"), "{sentence}");
                assert!(
                    sentence.contains("reload did not finish within 20s"),
                    "{sentence}"
                );
            }
            other => panic!("expected GiveUp, got {other:?}"),
        }
    }

    #[test]
    fn a_termination_during_a_reload_supersedes_its_timer() {
        let base = Instant::now();
        let mut guard = Guard::new();
        assert!(matches!(
            at(
                &mut guard,
                "crashed",
                Some("tauri://localhost/#/x"),
                base,
                0
            ),
            Action::Reload { attempt: 1, .. }
        ));
        let first_generation = guard.reload_generation();
        let second = at(
            &mut guard,
            "crashed",
            Some("tauri://localhost/#/x"),
            base,
            2,
        );
        assert_eq!(
            second,
            Action::Reload {
                url: "tauri://localhost/#/x".to_string(),
                attempt: 2,
            }
        );
        assert_eq!(
            guard.check_reload_timeout(first_generation, base + Duration::from_secs(20), FALLBACK),
            None
        );
        // The new reload still has its own deadline.
        let generation = guard.reload_generation();
        assert!(guard
            .check_reload_timeout(generation, base + Duration::from_secs(22), FALLBACK)
            .is_some());
    }

    #[test]
    fn immediate_crashes_are_bounded_and_say_what_to_do() {
        let base = Instant::now();
        let mut guard = Guard::new();
        let mut reloads = 0;
        let mut last = None;
        for step in 0..10 {
            let action = at(
                &mut guard,
                "crashed",
                Some("tauri://localhost/"),
                base,
                step,
            );
            match action {
                Action::Reload { .. } => reloads += 1,
                Action::GiveUp { sentence } => {
                    last = Some(sentence);
                    break;
                }
            }
        }
        assert_eq!(reloads, MAX_RECOVERIES);
        let sentence = last.expect("immediate crashes must stop with the sentence");
        assert!(sentence.contains("stopped 3 times in 2s"), "{sentence}");
    }
}
