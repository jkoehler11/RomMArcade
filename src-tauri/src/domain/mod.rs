//! Transport-independent Rust core (Phase 5 of #264).
//!
//! No Tauri types live here, so every module is unit-testable from
//! `cargo test --manifest-path src-tauri/Cargo.toml` on any host.

pub mod audio;
pub mod audiotags;
pub mod cheevos;
pub mod config;
pub mod controllers;
pub mod deeplink;
pub mod discs;
pub mod displays;
pub mod downloads;
pub mod emulator_updates;
pub mod hardware;
pub mod highscores;
pub mod inputs;
pub mod launching;
pub mod library;
pub mod lock;
pub mod media;
pub mod music;
pub mod naming;
#[cfg(target_os = "linux")]
pub mod old_storage;
pub mod pad_bindings;
pub mod pads;
pub mod page_settings;
pub mod paths;
#[cfg(target_os = "linux")]
pub mod placement;
pub mod player;
pub mod program;
pub mod readable;
pub mod romm;
pub mod saves;
pub mod scores;
pub mod start_button;
pub mod state;
pub mod status;
pub mod theme_store;
pub mod themes;
pub mod tls;
pub mod troubleshoot;
pub mod update_install;
pub mod updates;
