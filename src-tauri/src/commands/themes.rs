//! Getting and removing themes from the store.  Reading the store is the page
//! server's (`front/mod.rs`); these change files, so a locked cabinet refuses
//! them (`lock.rs`).

use std::sync::{Arc, OnceLock};

use serde_json::{json, Value};

use super::core::{CommandError, CoreState};
use super::emulation::away;
use crate::domain::theme_store::{Failure, Store};

pub fn store() -> &'static Store {
    static STORE: OnceLock<Store> = OnceLock::new();
    STORE.get_or_init(|| Store::new(crate::domain::paths::data_dir().join("themes")))
}

impl From<Failure> for CommandError {
    fn from(failure: Failure) -> Self {
        CommandError::new(failure.status, failure.message)
    }
}

/// `POST /api/theme-store/{id}`
#[tauri::command]
pub async fn core_theme_install(
    core: tauri::State<'_, Arc<CoreState>>,
    id: String,
) -> Result<Value, CommandError> {
    away(core, move |_| {
        store().install(&id)?;
        Ok(json!({"ok": true}))
    })
    .await
}

/// `DELETE /api/theme-store/{id}`
#[tauri::command]
pub async fn core_theme_remove(
    core: tauri::State<'_, Arc<CoreState>>,
    id: String,
) -> Result<Value, CommandError> {
    away(core, move |_| {
        store().remove(&id)?;
        Ok(json!({"ok": true}))
    })
    .await
}
