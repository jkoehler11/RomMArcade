//! Tauri 2 desktop shell for RomMArcade (Phase 0 of #264).
//!
//! This is the foundation spike: one window, one command (`app_status`), the
//! single-instance and deep-link plugins, and no ported domain behaviour.  The
//! Python service stays the backend until a later phase flips a namespace.

pub mod backend;
pub mod commands;
pub mod window_state;

use tauri::Manager;
use tauri_plugin_deep_link::DeepLinkExt;

pub fn run() {
    let status = commands::status::status_payload(None, backend::BackendView::absent());
    println!(
        "rommarcade: tauri shell {} ({}) runtime={}",
        status.version, status.build, status.runtime
    );

    let app = tauri::Builder::default()
        .manage(window_state::WindowState::default())
        // The single-instance plugin has to be first, and its deep-link
        // feature forwards a URL passed to the second launch to the plugin.
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            println!("rommarcade: second launch focused the running window");
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.unminimize();
                let _ = window.show();
                let _ = window.set_focus();
            }
        }))
        .plugin(tauri_plugin_deep_link::init())
        .invoke_handler(tauri::generate_handler![
            commands::status::app_status,
            commands::status::backend_retry
        ])
        .on_window_event(|window, event| {
            // A closed window is the end of the shell for the bundled service;
            // no sidecar may outlive the window that spawned it.
            if let tauri::WindowEvent::CloseRequested { .. } = event {
                if let Some(supervisor) = window.try_state::<backend::Supervisor>() {
                    supervisor.shutdown();
                }
            }
        })
        .setup(|app| {
            // Linux AppImages and Windows installs need runtime registration;
            // a packaged install may already have registered the scheme.
            #[cfg(any(target_os = "linux", all(debug_assertions, windows)))]
            {
                if let Err(error) = app.deep_link().register_all() {
                    eprintln!("rommarcade: deep-link registration failed: {error}");
                }
            }
            app.deep_link().on_open_url(|event| {
                println!("rommarcade: deep link {:?}", event.urls());
            });
            // A URL that started this process (Linux/Windows) arrives on argv
            // rather than through a second instance; hand it to the same
            // listener so the log records either route.
            app.deep_link().handle_cli_arguments(std::env::args());
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.set_focus();
            }
            // One source for the maximised label: GTK's window-state-event on
            // Linux, a post-map read elsewhere, both published to the webview.
            window_state::watch_main_window(app.handle());
            // Spawn the bundled sidecar, if this build carries it, and report
            // its state on `app_status`.
            let supervisor = backend::start(app.handle());
            app.manage(supervisor);
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while running RomMArcade");

    app.run(|handle, event| {
        if let tauri::RunEvent::Exit = event {
            if let Some(supervisor) = handle.try_state::<backend::Supervisor>() {
                supervisor.shutdown();
            }
        }
    });
}
