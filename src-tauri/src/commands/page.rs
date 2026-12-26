//! What the page keeps for itself (`domain/page_settings.rs`).

use std::sync::Arc;

use serde_json::{json, Map, Value};

use super::core::{CommandError, CoreState};
use super::emulation::away;
use crate::domain::page_settings;

/// `POST /api/page-settings`
#[tauri::command]
pub async fn core_page_settings_save(
    core: tauri::State<'_, Arc<CoreState>>,
    settings: Map<String, Value>,
) -> Result<Value, CommandError> {
    away(core, move |_| {
        page_settings::save(&page_settings::path(), &settings).map_err(|error| {
            CommandError::new(500, format!("The page's settings were not saved: {error}"))
        })?;
        Ok(json!({"ok": true}))
    })
    .await
}
