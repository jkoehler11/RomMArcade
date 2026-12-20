//! Tauri 2 desktop shell for RomMArcade (Phase 0 of #264).
//!
//! This is the foundation spike: one window, one command (`app_status`), the
//! single-instance and deep-link plugins, and no ported domain behaviour.  The
//! Python service stays the backend until a later phase flips a namespace.

pub mod backend;
pub mod commands;
pub mod deeplink;
pub mod domain;
pub mod front;
pub mod gst_env;
#[cfg(target_os = "linux")]
pub mod mpris;
pub mod native;
pub mod tray;
pub mod webview_guard;
pub mod window_state;

use tauri::{Emitter, Manager};
use tauri_plugin_deep_link::DeepLinkExt;

/// The release and, in a stamped build, the commit: `RomMArcade 1.2 (abc1234)`.
fn version_line(build: &str) -> String {
    let version = env!("ROMMARCADE_VERSION");
    if build.is_empty() {
        format!("RomMArcade {version}")
    } else {
        format!("RomMArcade {version} ({build})")
    }
}

pub fn run() {
    // The updater runs a new AppImage this way before it replaces the old one,
    // so this answers before anything else starts.
    if std::env::args().any(|arg| arg == "--version") {
        println!("{}", version_line(env!("ROMMARCADE_BUILD")));
        return;
    }
    // AppRun's GStreamer search path names a plugin directory this AppImage
    // no longer carries; clean it before the webview and sidecar spawn (#506).
    gst_env::clear_apprun_gstreamer_paths();
    let status = commands::status::status_payload(
        None,
        backend::BackendView::absent(),
        deeplink::DeeplinkStatus::default(),
    );
    println!(
        "rommarcade: tauri shell {} ({}) runtime={}",
        status.version, status.build, status.runtime
    );

    let core = std::sync::Arc::new(commands::core::CoreState::new());
    let core_status = core.status.clone();
    let core_setup = core.clone();
    let core_gate = core.clone();
    let handler: std::sync::Arc<dyn Fn(tauri::ipc::Invoke) -> bool + Send + Sync> =
        std::sync::Arc::new(tauri::generate_handler![
            commands::status::app_status,
            commands::status::core_status,
            commands::status::backend_retry,
            commands::core::core_log_tail,
            commands::core::core_favorites,
            commands::core::core_set_favorite,
            commands::core::core_collections,
            commands::core::core_collection_get,
            commands::core::core_collection_create,
            commands::core::core_collection_update,
            commands::core::core_collection_delete,
            commands::core::core_collection_roms_add,
            commands::core::core_collection_roms_remove,
            commands::core::core_virtual_collections,
            commands::core::core_play_next,
            commands::core::core_set_play_next,
            commands::core::core_rom_by_igdb,
            commands::core::core_task,
            commands::core::core_supported_platforms,
            commands::core::core_installs,
            commands::core::core_installs_repair,
            commands::core::core_rom_playtime,
            commands::core::core_rom_playtime_reset,
            commands::core::core_genres,
            commands::core::core_history,
            commands::core::core_rom_achievements,
            commands::core::core_achievements,
            commands::core::core_rom_notes,
            commands::core::core_rom_note_save,
            commands::core::core_rom_note_delete,
            commands::core::core_config_get,
            commands::core::core_debug,
            commands::core::core_displays,
            commands::core::core_controllers,
            commands::core::core_music_home,
            commands::core::core_music_games,
            commands::core::core_music_facets,
            commands::core::core_music_playlists,
            commands::core::core_music_favorite,
            commands::music::core_music_tracks,
            commands::music::core_music_favorites,
            commands::music::core_music_playlist_tracks,
            commands::music::core_rom_soundtracks,
            commands::music::core_rom_soundtrack_upload,
            commands::music::core_rom_soundtrack_delete,
            commands::music::core_rom_soundtracks_retag,
            commands::music::core_player_get,
            commands::music::core_player_update,
            commands::music::core_player_command,
            commands::window::core_window_action,
            commands::window::core_window_fullscreen,
            commands::lock::core_lock_status,
            commands::lock::core_lock_touch,
            commands::lock::core_lock_relock,
            commands::lock::core_lock_unlock,
            commands::lock::core_lock_enable,
            commands::lock::core_lock_disable,
            commands::lock::core_lock_set_pin,
            commands::core::core_deeplink_get,
            commands::core::core_deeplink_push,
            commands::core::core_rom_similar,
            commands::core::core_highscores_status,
            commands::core::core_rom_media,
            commands::core::core_rom_rescan,
            commands::core::core_rom_file_delete,
            commands::core::core_soundtrack_inspect,
            commands::core::core_firmware,
            commands::core::core_firmware_delete,
            commands::core::core_firmware_upload,
            commands::core::core_rom_doc_upload,
            commands::core::core_rom_gamefaqs,
            commands::core::core_rom_doc_delete,
            commands::core::core_rom_manual_redownload,
            commands::core::core_rom_manual_delete,
            commands::core::core_rom_screenshot_upload,
            commands::core::core_rom_screenshot_delete,
            commands::core::core_config_test,
            commands::core::core_servers_list,
            commands::core::core_servers_add,
            commands::core::core_servers_remove,
            commands::core::core_servers_activate,
            commands::core::core_pair_start,
            commands::core::core_pair_poll,
            commands::core::core_downloads_list,
            commands::core::core_downloads_cancel,
            commands::core::core_downloads_clear,
            commands::core::core_update_get,
            commands::core::core_update_check,
            commands::core::core_update_dismiss,
            commands::core::core_update_install,
            commands::shelf::core_roms,
            commands::shelf::core_genre_shelves,
            commands::shelf::core_collection_roms,
            commands::shelf::core_virtual_collection_roms,
            commands::shelf::core_library_refresh,
            commands::core::core_emulation_status,
            commands::core::core_emulation_input,
            commands::core::core_emulation_prepare_input,
            commands::core::core_emulation_layout,
            commands::core::core_emulation_launch_plan,
            commands::core::core_emulation_layout_set,
            commands::core::core_emulation_emulators,
            commands::core::core_emulation_bios,
            commands::core::core_emulation_saves,
            commands::core::core_emulation_configs,
            commands::platforms::core_platforms,
            commands::platforms::core_platforms_all,
            commands::platforms::core_platform_add,
            commands::platforms::core_library,
            commands::platforms::core_library_save,
            commands::platforms::core_rom,
            commands::uploads::core_upload_check,
            commands::installs::core_bios_fetch,
            commands::installs::core_install,
            commands::installs::core_pulse,
            commands::installs::core_uninstall,
            commands::bios::core_bios_local,
            commands::bios::core_bios_local_upload,
            commands::bios::core_bios_local_delete,
            commands::bios::core_bios_repair,
            commands::search::core_search,
            commands::saves::core_assets_delete,
            commands::saves::core_rom_saves,
            commands::tools::core_rom_troubleshoot,
            commands::tools::core_rom_highscores,
            commands::tools::core_rom_patch,
            commands::play::core_play,
            commands::play::core_play_stop,
            commands::play::core_game_session,
            commands::play::core_state_play,
            commands::states::core_rom_states,
            commands::saves::core_save_bind,
            commands::saves::core_save_change,
            commands::saves::core_save_channels,
            commands::saves::core_save_restore,
            commands::saves::core_save_slot,
            commands::saves::core_save_slot_create,
            commands::saves::core_save_snapshot,
            commands::saves::core_save_upload,
            commands::states::core_state_download,
            commands::states::core_state_upload,
            commands::states::core_states_clear,
            commands::settings::core_config_save,
            commands::emulation::core_emulation_platform,
            commands::emulation::core_emulation_choose_emulator,
            commands::emulation::core_emulation_config,
            commands::emulation::core_emulation_cores,
            commands::emulation::core_emulation_core_install,
            commands::emulation::core_emulation_core_uninstall,
            commands::emulation::core_emulation_install,
            commands::emulation::core_emulation_uninstall,
            commands::emulation::core_emulation_jobs,
            commands::emulation::core_emulation_job,
            commands::emulation::core_emulation_updates,
            commands::emulation::core_emulation_updates_check,
            commands::emulation::core_emulation_update,
            commands::emulation::core_emulation_cheevos,
            commands::emulation::core_emulation_cheevos_login,
            commands::emulation::core_emulation_cheevos_logout
        ]);
    let app = tauri::Builder::default()
        .manage(window_state::WindowState::default())
        .manage(core)
        .manage(core_status)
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
        // One gate for every command, before it runs: a ported write asks for
        // the operator exactly like the Python route it replaced.
        .invoke_handler(move |invoke| {
            match commands::lock::gate(&core_gate, invoke.message.command()) {
                // Tauri runs a plain command on the window's own thread, where
                // one slow RomM answer would freeze the whole window.
                Ok(()) => {
                    let handler = handler.clone();
                    tauri::async_runtime::spawn_blocking(move || {
                        let resolver = invoke.resolver.clone();
                        let command = invoke.message.command().to_string();
                        if !handler(invoke) {
                            resolver.reject(format!("Command {command} not found"));
                        }
                    });
                    true
                }
                Err(refusal) => {
                    invoke.resolver.reject(refusal);
                    true
                }
            }
        })
        .on_window_event(|window, event| {
            // Closing the main window backgrounds RomMArcade to the tray so
            // downloads, installs and uploads keep going; only Quit (or a
            // shell without a tray) stops the bundled service.
            if window.label() != "main" {
                return;
            }
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                let app = window.app_handle();
                api.prevent_close();
                if app.tray_by_id(tray::TRAY_ID).is_some() && window.hide().is_ok() {
                    let _ = app.emit("tray-hidden", ());
                    return;
                }
                if let Some(supervisor) = window.try_state::<backend::Supervisor>() {
                    supervisor.shutdown();
                }
                app.exit(0);
            }
        })
        .setup(move |app| {
            // Where the AppImage / installer put the bundled native library and
            // catalogue JSONs.  The core opens on the first emulation read.
            if let Ok(resource_dir) = app.path().resource_dir() {
                core_setup.set_resource_dir(resource_dir);
            }
            // Linux AppImages and Windows installs need runtime registration;
            // a packaged install may already have registered the scheme.  The
            // outcome is published on `app_status` (#467).
            let link_status = deeplink::register(app);
            app.manage(link_status);
            // A URL that names a game or a platform is parsed into a target
            // the page takes once (`GET /api/deeplink`); the Rust queue is
            // the one the Tauri window polls.
            let link_core = core_setup.clone();
            let link_app = app.handle().clone();
            app.deep_link().on_open_url(move |event| {
                for raw in event.urls() {
                    match crate::domain::deeplink::parse_deeplink(raw.as_str()) {
                        Ok(target) => {
                            commands::core::deeplink_accept(&link_core, target);
                        }
                        Err(message) => println!("rommarcade: deep link {raw}: {message}"),
                    }
                }
                if let Some(window) = link_app.get_webview_window("main") {
                    let _ = window.unminimize();
                    let _ = window.show();
                    let _ = window.set_focus();
                }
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
            webview_guard::install(app.handle());
            if let Err(error) = tray::start(app.handle()) {
                eprintln!("rommarcade: no tray icon: {error}");
            }
            core_setup.updates.watch();
            // What was still coming in when the app last closed.
            let resuming = core_setup.clone();
            std::thread::spawn(move || commands::installs::resume(&resuming));
            // Off the window's thread: a session bus that does not answer must
            // not hold up the start.
            #[cfg(target_os = "linux")]
            {
                let player = core_setup.player.clone();
                let app = app.handle().clone();
                std::thread::spawn(move || {
                    let raise = move || {
                        if let Some(window) = app.get_webview_window("main") {
                            let _ = window.unminimize();
                            let _ = window.show();
                            let _ = window.set_focus();
                        }
                    };
                    if let Err(error) = mpris::start(&player, raise) {
                        println!("rommarcade: no desktop media controls: {error}");
                    }
                });
            }
            // Spawn the bundled sidecar, if this build carries it, and report
            // its state on `app_status`.
            let resolver = app.asset_resolver();
            let front = front::Front::start(
                core_setup.clone(),
                Box::new(move |name| {
                    resolver
                        .get(name.to_string())
                        .map(|asset| (asset.bytes, asset.mime_type))
                }),
            );
            let front = front
                .inspect_err(|error| println!("rommarcade: front: {error}"))
                .ok();
            let supervisor = backend::start(app.handle(), front);
            let session_sink = supervisor.clone();
            core_setup
                .operator
                .set_listener(move |left| session_sink.share_operator(left));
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
