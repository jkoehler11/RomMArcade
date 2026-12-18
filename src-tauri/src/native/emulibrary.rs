//! The native EmuLibrary core behind its stable C ABI (Phase 6 of #264).
//!
//! `emulibrary_call` takes a JSON request string and returns a JSON string; the
//! rest of the ABI is create, destroy, free, last-error, version and
//! ABI-version.  That is the whole port surface — EmuLibrary decides emulator
//! inventory, layouts, launch plans and saves, and this wrapper owns the
//! handle, the string lifetimes and the error mapping.

use std::ffi::{CStr, CString};
use std::os::raw::{c_char, c_int, c_void};
use std::path::Path;
use std::sync::Mutex;

use libloading::Library;
use serde_json::Value;

type FnCreate = unsafe extern "C" fn(*const c_char) -> *mut c_void;
type FnCall = unsafe extern "C" fn(*mut c_void, *const c_char, *const c_char) -> *mut c_void;
type FnFree = unsafe extern "C" fn(*mut c_void);
type FnLastError = unsafe extern "C" fn() -> *const c_char;
type FnVersion = unsafe extern "C" fn() -> *const c_char;
type FnAbiVersion = unsafe extern "C" fn() -> c_int;
type FnDestroy = unsafe extern "C" fn(*mut c_void);

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct EmuLibraryError {
    pub message: String,
    /// The native error code (`PLATFORM_NOT_FOUND`, …) when the core sent one.
    pub code: Option<String>,
}

impl EmuLibraryError {
    pub(crate) fn new(message: impl Into<String>) -> Self {
        EmuLibraryError {
            message: message.into(),
            code: None,
        }
    }
}

impl std::fmt::Display for EmuLibraryError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter.write_str(&self.message)
    }
}

impl std::error::Error for EmuLibraryError {}

struct Symbols {
    create: FnCreate,
    call: FnCall,
    free: FnFree,
    last_error: FnLastError,
    version: FnVersion,
    abi_version: FnAbiVersion,
    destroy: FnDestroy,
}

impl Symbols {
    fn load(library: &Library) -> Result<Self, EmuLibraryError> {
        unsafe {
            Ok(Symbols {
                create: symbol(library, b"emulibrary_create\0")?,
                call: symbol(library, b"emulibrary_call\0")?,
                free: symbol(library, b"emulibrary_free_string\0")?,
                last_error: symbol(library, b"emulibrary_last_error\0")?,
                version: symbol(library, b"emulibrary_version\0")?,
                abi_version: symbol(library, b"emulibrary_abi_version\0")?,
                destroy: symbol(library, b"emulibrary_destroy\0")?,
            })
        }
    }
}

unsafe fn symbol<T: Copy>(library: &Library, name: &[u8]) -> Result<T, EmuLibraryError> {
    library.get::<T>(name).map(|value| *value).map_err(|error| {
        let label = String::from_utf8_lossy(&name[..name.len().saturating_sub(1)]);
        EmuLibraryError::new(format!("EmuLibrary symbol {label} is missing: {error}"))
    })
}

struct Inner {
    // Held so the function pointers stay valid for as long as the handle.
    _library: Library,
    symbols: Symbols,
    handle: usize,
}

/// One open EmuLibrary native core.
pub struct EmuLibrary {
    inner: Mutex<Inner>,
}

fn last_error(symbols: &Symbols) -> String {
    unsafe {
        let pointer = (symbols.last_error)();
        if pointer.is_null() {
            String::new()
        } else {
            CStr::from_ptr(pointer).to_string_lossy().into_owned()
        }
    }
}

impl EmuLibrary {
    /// Load the shared library and create one core handle with `config`
    /// (`home`, `data_dir`, `config_file`, `state_dir`, as Python passes it).
    pub fn load(path: &Path, config: &Value) -> Result<Self, EmuLibraryError> {
        let library = unsafe { Library::new(path) }.map_err(|error| {
            EmuLibraryError::new(format!(
                "could not load EmuLibrary at {}: {error}",
                path.display()
            ))
        })?;
        let symbols = Symbols::load(&library)?;
        let payload = serde_json::to_string(config)
            .map_err(|error| EmuLibraryError::new(format!("bad EmuLibrary config: {error}")))?;
        let payload = CString::new(payload)
            .map_err(|_| EmuLibraryError::new("EmuLibrary config contains a NUL byte"))?;
        let handle = unsafe { (symbols.create)(payload.as_ptr()) };
        if handle.is_null() {
            let detail = last_error(&symbols);
            let message = if detail.is_empty() {
                "native EmuLibrary create failed".to_string()
            } else {
                detail
            };
            return Err(EmuLibraryError::new(message));
        }
        Ok(EmuLibrary {
            inner: Mutex::new(Inner {
                _library: library,
                symbols,
                handle: handle as usize,
            }),
        })
    }

    pub fn version(&self) -> String {
        let Ok(inner) = self.inner.lock() else {
            return String::new();
        };
        unsafe {
            let pointer = (inner.symbols.version)();
            if pointer.is_null() {
                String::new()
            } else {
                CStr::from_ptr(pointer).to_string_lossy().into_owned()
            }
        }
    }

    pub fn abi_version(&self) -> i32 {
        let Ok(inner) = self.inner.lock() else {
            return 0;
        };
        unsafe { (inner.symbols.abi_version)() }
    }

    /// Call one ABI method and unwrap the `{ok, data}` envelope.
    pub fn call(&self, method: &str, payload: &Value) -> Result<Value, EmuLibraryError> {
        let inner = self
            .inner
            .lock()
            .map_err(|_| EmuLibraryError::new("EmuLibrary handle is closed"))?;
        if inner.handle == 0 {
            return Err(EmuLibraryError::new("EmuLibrary handle is closed"));
        }
        let method_c = CString::new(method)
            .map_err(|_| EmuLibraryError::new("EmuLibrary method contains a NUL byte"))?;
        let payload_text = serde_json::to_string(payload)
            .map_err(|error| EmuLibraryError::new(format!("bad EmuLibrary payload: {error}")))?;
        let payload_c = CString::new(payload_text)
            .map_err(|_| EmuLibraryError::new("EmuLibrary payload contains a NUL byte"))?;
        let raw = unsafe {
            (inner.symbols.call)(
                inner.handle as *mut c_void,
                method_c.as_ptr(),
                payload_c.as_ptr(),
            )
        };
        if raw.is_null() {
            return Err(EmuLibraryError::new(format!(
                "native EmuLibrary returned no payload for {method}"
            )));
        }
        let text = unsafe { CStr::from_ptr(raw as *const c_char) }
            .to_string_lossy()
            .into_owned();
        unsafe { (inner.symbols.free)(raw) };
        let result: Value = serde_json::from_str(&text).map_err(|error| {
            EmuLibraryError::new(format!(
                "EmuLibrary answered non-JSON for {method}: {error}"
            ))
        })?;
        if result.get("ok").and_then(Value::as_bool) != Some(true) {
            let error = result.get("error");
            let message = error
                .and_then(|value| value.get("message"))
                .and_then(Value::as_str)
                .or_else(|| error.and_then(Value::as_str))
                .map(str::to_string)
                .unwrap_or_else(|| format!("{method} failed"));
            let code = error
                .and_then(|value| value.get("code"))
                .and_then(Value::as_str)
                .map(str::to_string);
            return Err(EmuLibraryError { message, code });
        }
        Ok(result.get("data").cloned().unwrap_or(Value::Null))
    }
}

impl Drop for EmuLibrary {
    fn drop(&mut self) {
        if let Ok(mut inner) = self.inner.lock() {
            let handle = std::mem::replace(&mut inner.handle, 0);
            if handle != 0 {
                unsafe { (inner.symbols.destroy)(handle as *mut c_void) };
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use std::path::PathBuf;

    fn native_dir() -> PathBuf {
        PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .join("..")
            .join("rommarcade")
            .join("native")
    }

    fn library_path() -> PathBuf {
        let dir = native_dir();
        if cfg!(target_os = "windows") {
            dir.join("emulibrary.dll")
        } else if cfg!(target_os = "macos") {
            dir.join("libemulibrary.dylib")
        } else if cfg!(target_arch = "aarch64") {
            dir.join("linux-aarch64").join("libemulibrary.so")
        } else {
            dir.join("libemulibrary.so")
        }
    }

    fn open_core() -> (EmuLibrary, PathBuf) {
        let scratch = std::env::temp_dir().join(format!(
            "rommarcade-native-{}-{}",
            std::process::id(),
            uuid::Uuid::new_v4().simple()
        ));
        let state = scratch.join("state");
        std::fs::create_dir_all(&state).unwrap();
        let config = json!({
            "home": scratch.to_string_lossy(),
            "data_dir": native_dir().to_string_lossy(),
            "config_file": scratch.join("config.json").to_string_lossy(),
            "state_dir": state.to_string_lossy(),
        });
        let core = EmuLibrary::load(&library_path(), &config)
            .expect("the bundled EmuLibrary core loads and creates");
        (core, scratch)
    }

    #[test]
    fn reports_version_and_abi() {
        let (core, _scratch) = open_core();
        assert!(!core.version().is_empty(), "emulibrary_version is reported");
        assert!(
            core.abi_version() >= 1,
            "emulibrary_abi_version is reported"
        );
    }

    #[test]
    fn status_and_platform_mapping_come_back_through_the_envelope() {
        let (core, _scratch) = open_core();
        let status = core.call("status", &json!({})).unwrap();
        assert_eq!(status["available"], json!(true));
        assert!(status["version"].is_string());
        let mapping = core
            .call("platform_mapping", &json!({"platform": "nes"}))
            .unwrap();
        assert_eq!(mapping["platform"], json!("nes"));
        assert_eq!(mapping["slug"], json!("nes"));
        let layout = core.call("layout", &json!({})).unwrap();
        assert!(layout["roms_root"].is_string());
    }

    #[test]
    fn an_unknown_method_is_a_typed_error_not_a_panic() {
        let (core, _scratch) = open_core();
        let error = core
            .call("no_such_emulibrary_method", &json!({}))
            .unwrap_err();
        assert!(!error.message.is_empty());
    }
}
