//! The RetroAchievements account the app remembers between sign-ins.
//!
//! Each emulator keeps its own copy; this one lets the app offer the same
//! account to an emulator installed tomorrow.  It is a secret: the file is
//! private to the user and no answer carries the token.

use std::fs;
use std::io::{self, Write};
use std::path::PathBuf;

use serde_json::{json, Value};

const TOKEN_KIND: &str = "connect-login-token";

pub struct AccountStore {
    path: PathBuf,
}

#[derive(Default)]
pub struct Account {
    pub username: String,
    pub token: String,
    /// 0.13.0 stored the Web API key, which cannot sign an emulator in.
    pub legacy: bool,
}

impl AccountStore {
    pub fn new(path: PathBuf) -> Self {
        AccountStore { path }
    }

    pub fn account(&self) -> Account {
        let data: Value = fs::read(&self.path)
            .ok()
            .and_then(|bytes| serde_json::from_slice(&bytes).ok())
            .unwrap_or(Value::Null);
        let text = |key: &str| data[key].as_str().unwrap_or("").to_string();
        let token = text("token");
        let legacy = !token.is_empty() && data["kind"] != TOKEN_KIND;
        Account {
            username: text("username"),
            token: if legacy { String::new() } else { token },
            legacy,
        }
    }

    pub fn summary(&self) -> Value {
        let account = self.account();
        json!({
            "username": account.username,
            "token_set": !account.token.is_empty(),
            "legacy": account.legacy,
        })
    }

    pub fn save(&self, username: &str, token: &str) -> io::Result<()> {
        if let Some(parent) = self.path.parent() {
            fs::create_dir_all(parent)?;
        }
        let temp = self.path.with_extension("json.part");
        let _ = fs::remove_file(&temp);
        let mut options = fs::OpenOptions::new();
        options.write(true).create_new(true);
        #[cfg(unix)]
        std::os::unix::fs::OpenOptionsExt::mode(&mut options, 0o600);
        let body = json!({"kind": TOKEN_KIND, "username": username, "token": token});
        options
            .open(&temp)?
            .write_all(body.to_string().as_bytes())?;
        fs::rename(&temp, &self.path)
    }

    pub fn clear(&self) -> io::Result<()> {
        match fs::remove_file(&self.path) {
            Err(error) if error.kind() != io::ErrorKind::NotFound => Err(error),
            _ => Ok(()),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_account_is_private_and_an_old_web_api_key_is_not_a_token() {
        let dir = std::env::temp_dir().join(format!("rommarcade-cheevos-{}", uuid::Uuid::new_v4()));
        let store = AccountStore::new(dir.join("cheevos.json"));
        assert_eq!(store.summary()["token_set"], false);
        store.save("me", "secret").unwrap();
        store.save("me", "secret2").unwrap();
        assert_eq!(store.account().token, "secret2");
        assert!(!store.summary().to_string().contains("secret"));
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mode = fs::metadata(dir.join("cheevos.json"))
                .unwrap()
                .permissions()
                .mode();
            assert_eq!(mode & 0o777, 0o600);
        }
        fs::write(
            dir.join("cheevos.json"),
            r#"{"username":"me","token":"key"}"#,
        )
        .unwrap();
        assert!(store.account().legacy && store.account().token.is_empty());
        store.clear().unwrap();
        store.clear().unwrap();
        assert_eq!(store.account().username, "");
        fs::remove_dir_all(dir).unwrap();
    }
}
